"""Decision backends for Algorithm 1 phase 3d.

``UtilityBackend`` is a seeded multinomial-logit oracle. It exists so the engine
runs at zero API cost and so inventory, accounting and pairing can be tested
independently of any model. It encodes the four archetype prompts of section
III.D.3 as utility terms, including the luxury quality-signaling response that
the paper reports as emergent from LLM reasoning. Encoding it explicitly means
this backend can reproduce that reversal, but it cannot be evidence that the
reversal emerges; only a real model run can show that.

``RuleBasedBackend`` implements the paper's adapted reservation-price baseline
(equations 16-17).

``LLMBackend`` is the wiring point for a real model. It refuses to run without
an approved call budget.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace

from .icws_agents import Agent, LoyaltyTier
from .icws_env import CATEGORY_BY_CODE
from .icws_llm import ChatClient, ProviderConfig
from .icws_prompt import DayContext, Decision, build_prompt, parse_decisions
from .icws_reference import Archetype

# ASSUMPTION: net-value anchors in currency units. They are calibrated so the
# static arm reproduces the conversion rates the paper reports (46.4 / 83.3 /
# 35.4 / 57.1 percent), which means they absorb the value of the outside option
# and are not literal reservation prices.
WILLINGNESS: dict[Archetype, float] = {
    Archetype.BUDGET: 158.0,
    Archetype.BUSINESS: 188.0,
    Archetype.LEISURE: 151.0,
    Archetype.LUXURY: 160.0,
}

# ASSUMPTION: penalty for paying above the reference price.
FAIRNESS: dict[Archetype, float] = {
    Archetype.BUDGET: 1.00,
    Archetype.BUSINESS: 0.10,
    Archetype.LEISURE: 0.90,
    Archetype.LUXURY: 0.30,
}

# ASSUMPTION: penalty for discounts deep enough to read as a quality signal.
QUALITY_SIGNAL: dict[Archetype, float] = {
    Archetype.BUDGET: 0.0,
    Archetype.BUSINESS: 0.0,
    Archetype.LEISURE: 0.0,
    Archetype.LUXURY: 3.0,
}

# ASSUMPTION: the luxury prompt refuses low-category rooms.
MIN_QUALITY: dict[Archetype, float] = {
    Archetype.BUDGET: 0.0,
    Archetype.BUSINESS: 0.0,
    Archetype.LEISURE: 0.0,
    Archetype.LUXURY: 30.0,
}

# ASSUMPTION: discount depth that starts to read as a quality signal.
DISCOUNT_FLOOR = 0.95

# ASSUMPTION: numeric loyalty bonus for the utility backend.
LOYALTY_BONUS: dict[LoyaltyTier, float] = {
    LoyaltyTier.LOW: 0.0,
    LoyaltyTier.MEDIUM: 4.0,
    LoyaltyTier.HIGH: 8.0,
}

# ASSUMPTION: price-sensitivity heterogeneity. A small scale means the archetype
# reacts sharply to a price move, which is how the budget segment gains 46
# percentage points in the paper while business gains 8.
SCALE: dict[Archetype, float] = {
    Archetype.BUDGET: 8.0,
    Archetype.BUSINESS: 45.0,
    Archetype.LEISURE: 11.0,
    Archetype.LUXURY: 30.0,
}

# ASSUMPTION: within-agent category tie-breaking noise.
CATEGORY_NOISE = 2.0


class Backend:
    """Interface a decision backend must implement."""

    name: str

    def decide(self, context: DayContext, rng: random.Random) -> tuple[list[Decision], int]:
        raise NotImplementedError


def _gumbel(rng: random.Random, scale: float) -> float:
    return -scale * math.log(-math.log(rng.random()))


@dataclass
class UtilityBackend(Backend):
    """Seeded logit oracle. Not evidence about LLM behaviour."""

    name: str = "utility-mock"

    def utilities(self, agent: Agent, context: DayContext) -> dict[str, float]:
        base = WILLINGNESS[agent.archetype]
        loyalty = LOYALTY_BONUS[agent.loyalty]
        fairness = FAIRNESS[agent.archetype]
        signal = QUALITY_SIGNAL[agent.archetype]
        floor = MIN_QUALITY[agent.archetype]
        options: dict[str, float] = {"none": 0.0}
        for code in context.availability.get(agent.index, ()):
            category = CATEGORY_BY_CODE[code]
            if category.quality < floor:
                continue
            price = context.prices[code]
            reference = context.reference_prices[code]
            utility = (
                base
                + category.quality
                + loyalty
                - price
                - fairness * max(0.0, price - reference)
                - signal * max(0.0, DISCOUNT_FLOOR * reference - price)
            )
            options[code] = utility
        return options

    def decide(self, context: DayContext, rng: random.Random) -> tuple[list[Decision], int]:
        decisions: list[Decision] = []
        for agent in context.agents:
            options = self.utilities(agent, context)
            shock = _gumbel(rng, SCALE[agent.archetype])
            scored = {"none": 0.0}
            for code, value in options.items():
                if code == "none":
                    continue
                scored[code] = value + shock + _gumbel(rng, CATEGORY_NOISE)
            best = max(scored, key=lambda code: scored[code])
            if best == "none":
                decisions.append(Decision(agent.index, None, "no_booking"))
            else:
                decisions.append(Decision(agent.index, best, "value"))
        return decisions, 0


@dataclass
class RuleBasedBackend(Backend):
    """Reservation-price baseline of equations 16-17."""

    name: str = "rule-baseline"
    tolerance: dict[Archetype, float] | None = None

    def __post_init__(self) -> None:
        if self.tolerance is None:
            self.tolerance = {
                Archetype.BUDGET: 0.85,
                Archetype.BUSINESS: 1.15,
                Archetype.LEISURE: 0.95,
                Archetype.LUXURY: 1.25,
            }

    def decide(self, context: DayContext, rng: random.Random) -> tuple[list[Decision], int]:
        multiplier = {
            LoyaltyTier.LOW: 1.00,
            LoyaltyTier.MEDIUM: 1.05,
            LoyaltyTier.HIGH: 1.10,
        }
        decisions: list[Decision] = []
        for agent in context.agents:
            tolerance = self.tolerance[agent.archetype]
            loyalty = multiplier[agent.loyalty]
            affordable: list[tuple[float, str]] = []
            for code in context.availability.get(agent.index, ()):
                category = CATEGORY_BY_CODE[code]
                reference = context.reference_prices[code]
                preference = 1.0 + category.quality / 200.0
                willingness = tolerance * reference * loyalty * preference
                if context.prices[code] <= willingness:
                    affordable.append((category.quality, code))
            if affordable:
                _, chosen = max(affordable)
                decisions.append(Decision(agent.index, chosen, "reservation_price"))
            else:
                decisions.append(Decision(agent.index, None, "below_reservation"))
        return decisions, 0


@dataclass
class LLMBackend(Backend):
    """Real model adapter: one batched call per simulation day.

    ``decision_passes`` must stay at 1 when this backend is used, so a
    replication spends exactly one call per day as the paper specifies.
    """

    client: ChatClient
    name: str = "llm"
    prompt_variant: str = "paper"

    @classmethod
    def from_env(
        cls,
        max_calls: int | None = None,
        env: dict[str, str] | None = None,
        prompt_variant: str = "paper",
        debug_usage: bool | None = None,
    ) -> "LLMBackend":
        config = ProviderConfig.from_env(env)
        if debug_usage is not None:
            config = replace(config, debug_usage=debug_usage)
        return cls(
            client=ChatClient(config=config, max_calls=max_calls),
            prompt_variant=prompt_variant,
        )

    def decide(self, context: DayContext, rng: random.Random) -> tuple[list[Decision], int]:
        raw = self.client.complete(build_prompt(context, self.prompt_variant))
        return parse_decisions(raw, context)
