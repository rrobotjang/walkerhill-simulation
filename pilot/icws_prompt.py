"""Prompt construction and response parsing for Algorithm 1 phase 3.

Paper section III.E: one batched call per simulation day, shared environment
state once, then the profiles and trip attributes of every active agent, with a
JSON array returned. Section III.E.2 fixes the fallbacks: a malformed,
unparsable, or invalid-category response assigns no_booking to that agent, and
the invalid-response rate is tracked as a reliability metric.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from .icws_agents import ARCHETYPE_PROMPT, Agent
from .icws_env import CATEGORIES
from .icws_reference import Archetype


@dataclass(frozen=True)
class DayContext:
    """Global state of one simulation day plus the active agents."""

    day: int
    prices: dict[str, float]
    competitor_prices: dict[str, float]
    reference_prices: dict[str, float]
    categories: tuple[str, ...]
    agents: tuple[Agent, ...]
    availability: dict[int, tuple[str, ...]]


@dataclass(frozen=True)
class Decision:
    agent_index: int
    category: str | None
    reason: str | None = None


INSTRUCTIONS = (
    "You are simulating the booking decisions of several hotel guests. "
    "The shared environment state is given once. Each customer profile follows, "
    "with that customer's behavioral archetype and loyalty modifier. "
    "Return one decision per customer as a JSON array and nothing else. "
    "Each element must be {\"agent_id\": <int>, \"choice\": <room category code or null>, "
    "\"reason\": <short string>}. Use null when the customer does not book."
)

# Our addition, not the paper's wording. The paper publishes archetype
# descriptions only; with those alone the model books almost every customer
# because nothing gives it a reason to decline. This clause makes the outside
# option explicit so the counterfactual has a demand margin to move.
OUTSIDE_OPTION = (
    "DECISION RULE. Each customer may decline to book. Declining is a correct "
    "outcome, not a failure. Choose null when every available room costs more "
    "than this customer would reasonably pay given their archetype and trip, or "
    "when no available room meets their stated needs. Do not book merely to "
    "complete the task."
)

PROMPT_VARIANTS: dict[str, str] = {
    "paper": "",
    "outside_option": OUTSIDE_OPTION,
}

OUTPUT_SCHEMA = (
    '[{"agent_id": 0, "choice": "C04", "reason": "..."}, '
    '{"agent_id": 1, "choice": null, "reason": "..."}]'
)


def build_stable_prefix(variant: str = "paper") -> str:
    """The cacheable part of the prompt.

    Everything here is byte-identical on every call so a provider with prefix
    caching can reuse it across all 31 days and all replications. Nothing that
    varies per day may enter this string. The variant is fixed for a whole run.
    """
    if variant not in PROMPT_VARIANTS:
        raise ValueError(f"unknown prompt variant {variant!r}")
    archetype_legend = {
        archetype.value: ARCHETYPE_PROMPT[archetype] for archetype in Archetype
    }
    catalog = [
        {
            "code": category.code,
            "name": category.name,
            "max_occupancy": category.max_occupancy,
            "units": category.units,
            "features": category.features,
        }
        for category in CATEGORIES
    ]
    parts = [
        INSTRUCTIONS,
        "ARCHETYPES=" + json.dumps(archetype_legend, ensure_ascii=False),
        "ROOM_CATALOG=" + json.dumps(catalog, ensure_ascii=False),
        "OUTPUT_SCHEMA=" + OUTPUT_SCHEMA,
    ]
    if PROMPT_VARIANTS[variant]:
        parts.append(PROMPT_VARIANTS[variant])
    return "\n".join(parts)


def build_day_suffix(context: DayContext) -> str:
    """The part that changes every simulation day: prices and active customers."""
    state = {
        "day": context.day,
        "room_categories": list(context.categories),
        "nightly_prices": context.prices,
        "competitor_nightly_prices": context.competitor_prices,
        "reference_prices": context.reference_prices,
    }
    customers = []
    for agent in context.agents:
        block = agent.profile()
        block["bookable_categories"] = list(context.availability.get(agent.index, ()))
        block["loyalty_modifier"] = agent.loyalty_modifier()
        customers.append(block)
    return "\n".join(
        (
            "ENVIRONMENT=" + json.dumps(state, ensure_ascii=False),
            "CUSTOMERS=" + json.dumps(customers, ensure_ascii=False),
        )
    )


def build_prompt(context: DayContext, variant: str = "paper") -> str:
    """One batched prompt. Stable prefix first so the provider can cache it."""
    return build_stable_prefix(variant) + "\n" + build_day_suffix(context)


def parse_decisions(raw: str, context: DayContext) -> tuple[list[Decision], int]:
    """Validate one batch response. Returns decisions in agent order and the
    number of agent slots that fell back to no_booking."""
    known = {agent.index for agent in context.agents}
    accepted: dict[int, Decision] = {}
    invalid = 0

    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        payload = None

    if not isinstance(payload, list):
        return (
            [Decision(agent.index, None, "invalid_json") for agent in context.agents],
            len(context.agents),
        )

    for item in payload:
        if not isinstance(item, dict):
            invalid += 1
            continue
        agent_id = item.get("agent_id")
        choice = item.get("choice")
        if not isinstance(agent_id, int) or agent_id not in known:
            invalid += 1
            continue
        if choice is not None and choice not in context.categories:
            invalid += 1
            choice = None
        reason = item.get("reason")
        accepted[agent_id] = Decision(agent_id, choice, reason if isinstance(reason, str) else None)

    decisions: list[Decision] = []
    for agent in context.agents:
        decision = accepted.get(agent.index)
        if decision is None:
            invalid += 1
            decisions.append(Decision(agent.index, None, "missing"))
        else:
            decisions.append(decision)
    return decisions, invalid
