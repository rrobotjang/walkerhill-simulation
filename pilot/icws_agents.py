"""Customer agents for the ICWS 2026 reference design (Algorithm 1 phase 2).

Each agent carries the observables the paper conditions on (lead time, trip
length, occupant profile), the archetype sampled from the paper's softmax
posterior (equations 13-14), and a loyalty tier from the separate
stratification.

The loyalty adjustment is not a numeric coefficient in the paper. Section
III.D.4 states that loyalty is an independent modifier appended to every
archetype prompt, so the paper's LLM path receives text, not a multiplier. The
rule-based baseline of section III.F instead multiplies willingness to pay by
L_i. Both forms are exposed here; the deterministic backend of icws_backend
uses the third, numeric form and says so.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum

from .icws_env import HORIZON_DAYS, arrival_rates
from .icws_reference import PAPER_PRIORS, Archetype, Observable, archetypes

# PAPER: loyalty tiers 68 low, 36 medium, 8 high out of 112.
LOYALTY_COUNTS: dict[str, int] = {"low": 68, "medium": 36, "high": 8}

# ASSUMPTION: eight lead-time windows (paper Figure 3 has eight; values are not
# published), six trip-length intervals, joint adult/child composition.
LEAD_WINDOWS: tuple[tuple[int, int, float], ...] = (
    (0, 3, 0.22),
    (4, 7, 0.18),
    (8, 14, 0.16),
    (15, 21, 0.13),
    (22, 30, 0.11),
    (31, 45, 0.09),
    (46, 60, 0.06),
    (61, 120, 0.05),
)

TRIP_LENGTHS: tuple[tuple[int, int, float], ...] = (
    (1, 1, 0.50),
    (2, 2, 0.26),
    (3, 3, 0.13),
    (4, 4, 0.07),
    (5, 5, 0.03),
    (6, 8, 0.01),
)

OCCUPANCIES: tuple[tuple[int, int, float], ...] = (
    (1, 0, 0.30),
    (2, 0, 0.42),
    (2, 1, 0.10),
    (2, 2, 0.06),
    (1, 1, 0.07),
    (3, 0, 0.05),
)


class LoyaltyTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


# PAPER: verbatim archetype prompts, section III.D.3.
ARCHETYPE_PROMPT: dict[Archetype, str] = {
    Archetype.BUDGET: (
        "You are simulating a hotel guest making a booking decision. You are highly "
        "price-sensitive, and your primary goal is to find the lowest price that meets "
        "your basic needs. You compare all available room options and always prefer the "
        "cheapest acceptable room. You do not pay extra for amenities, views, or higher "
        "room categories unless the price difference is negligible. You are aware of "
        "competitor hotel prices and will not book if this hotel's prices are meaningfully "
        "higher than alternatives for equivalent rooms. You avoid booking if no room falls "
        "within what you consider a reasonable price range. You are less concerned about "
        "room quality, decor, or extra features."
    ),
    Archetype.BUSINESS: (
        "You are simulating a hotel guest making a booking decision. You are travelling for "
        "work and value convenience and reliability over cost. You are not highly "
        "price-sensitive; your stay is typically covered by an employer or expense account. "
        "You prefer a room that is comfortable and functional: reliable Wi-Fi and a quiet "
        "environment matter more than luxury amenities. You book when you find a suitable "
        "room without extensive comparison, as your time is more valuable than potential "
        "savings. Because your stay date is close or your schedule is fixed, you have a high "
        "urgency to secure a booking now rather than wait. You are unlikely to switch to a "
        "competitor hotel unless this hotel has no available rooms."
    ),
    Archetype.LUXURY: (
        "You are simulating a hotel guest making a booking decision. You prioritize room "
        "quality, comfort, and experience above all else. You prefer higher-category rooms "
        "with better views, premium amenities, and more space. You are willing to pay more "
        "for a better room; price sensitivity is low. You compare room options carefully "
        "based on quality and amenities, not primarily on price. If the price difference "
        "between a standard and a premium room is reasonable, you will choose the premium "
        "room. You expect pricing to reflect room quality; if prices feel unjustified "
        "relative to the room description, you may reconsider. You do not book low-category "
        "rooms even if they are the cheapest option available."
    ),
    Archetype.LEISURE: (
        "You are simulating a hotel guest making a booking decision. You are travelling for "
        "leisure and seek a balance between value and comfort. You are moderately "
        "price-sensitive: you want a fair price, but you are willing to pay somewhat more "
        "for a noticeably better room. You evaluate whether the current price feels fair "
        "relative to what you expect for this type of hotel, the season, and what "
        "competitors offer for similar rooms. If the price difference between a lower and a "
        "higher room category is small, you may upgrade for better comfort. You will not "
        "book if prices feel significantly higher than expected without obvious "
        "justification. You may choose not to book immediately if prices seem high and your "
        "stay date is not urgent."
    ),
}

# PAPER: verbatim loyalty modifier, section III.D.4.
LOYALTY_MODIFIER: str = (
    "Your loyalty level towards this hotel is: {tier}. If high, you prefer this hotel even "
    "if its prices are slightly above competitor rates. If medium, you weigh loyalty "
    "alongside price and value. If low, you make your decision based purely on price, room "
    "quality, and competitor availability."
)

ARCHETYPE_LABEL: dict[Archetype, str] = {
    Archetype.BUDGET: "예산형",
    Archetype.BUSINESS: "비즈니스형",
    Archetype.LUXURY: "고급형",
    Archetype.LEISURE: "레저형",
}

# ASSUMPTION: numeric loyalty multiplier for the rule-based baseline (eq. 16).
LOYALTY_MULTIPLIER: dict[LoyaltyTier, float] = {
    LoyaltyTier.LOW: 1.00,
    LoyaltyTier.MEDIUM: 1.05,
    LoyaltyTier.HIGH: 1.10,
}


@dataclass(frozen=True)
class Agent:
    """One synthetic customer."""

    index: int
    stay_date: int
    book_time: int
    lead_days: int
    nights: int
    adults: int
    children: int
    archetype: Archetype
    loyalty: LoyaltyTier

    @property
    def stay_dates(self) -> tuple[int, ...]:
        return tuple(self.stay_date + offset for offset in range(self.nights))

    def loyalty_modifier(self) -> str:
        return LOYALTY_MODIFIER.format(tier=self.loyalty.value)

    def profile(self) -> dict[str, object]:
        return {
            "agent_id": self.index,
            "archetype": self.archetype.value,
            "loyalty": self.loyalty.value,
            "stay_date": self.stay_date,
            "nights": self.nights,
            "adults": self.adults,
            "children": self.children,
            "lead_days": self.lead_days,
        }


def _sample_window(rng: random.Random, windows: tuple[tuple[int, int, float], ...]) -> int:
    low, high, _ = rng.choices(windows, weights=[w for _, _, w in windows], k=1)[0]
    return rng.randint(low, high)


def _quota_assign(
    posteriors: list[dict[Archetype, float]],
    counts: dict[Archetype, int],
    rng: random.Random,
) -> list[Archetype]:
    """Assign archetypes so the counts match the paper's stratification.

    The paper reports exact strata (28/12/65/7) while also describing
    probabilistic assignment. Quota repair keeps both: the posterior orders the
    agents, the quota fixes the counts.
    """
    total = len(posteriors)
    target_total = sum(counts.values())
    if target_total != total:
        raise ValueError(f"quota sums to {target_total}, population is {total}")

    assigned: list[Archetype | None] = [None] * total
    remaining = dict(counts)
    order = sorted(range(total), key=lambda i: -max(posteriors[i].values()))
    for index in order:
        best = max(posteriors[index], key=lambda k: posteriors[index][k])
        if remaining[best] > 0:
            assigned[index] = best
            remaining[best] -= 1

    leftovers = [i for i in range(total) if assigned[i] is None]
    for archetype, count in remaining.items():
        for _ in range(count):
            if not leftovers:
                break
            chosen = max(leftovers, key=lambda i: posteriors[i][archetype])
            assigned[chosen] = archetype
            leftovers.remove(chosen)

    if leftovers:
        raise RuntimeError("quota repair left unassigned agents")
    result = [archetype for archetype in assigned if archetype is not None]
    rng.shuffle(result)
    return result


def _sample_lead(rng: random.Random, stay_date: int) -> int:
    """Sample a lead time that actually fits before the stay date.

    The previous code sampled a lead and then clamped it with min(lead, stay-1),
    which piled every overshoot onto booking day 1: 51 of 112 agents landed in
    one batch and seven days had no arrivals at all. Truncating and renormalising
    the lead windows keeps the published shape instead of collapsing it.
    """
    ceiling = stay_date - 1
    weights: list[float] = []
    spans: list[tuple[int, int]] = []
    for low, high, weight in LEAD_WINDOWS:
        low_fit = max(low, 0)
        high_fit = min(high, ceiling)
        if high_fit < low_fit:
            weights.append(0.0)
            spans.append((0, 0))
        else:
            weights.append(weight * (high_fit - low_fit + 1))
            spans.append((low_fit, high_fit))
    if sum(weights) <= 0.0:
        return 0
    index = rng.choices(range(len(LEAD_WINDOWS)), weights=weights, k=1)[0]
    low_fit, high_fit = spans[index]
    return rng.randint(low_fit, high_fit)


def build_agents(
    rng: random.Random,
    target: int = 112,
    quota: bool = True,
) -> tuple[Agent, ...]:
    """Algorithm 1 phase 2: sample arrivals, trip attributes, then personas."""
    counts = {archetype: round(PAPER_PRIORS[archetype] * target) for archetype in Archetype}
    drift = target - sum(counts.values())
    counts[Archetype.LEISURE] += drift
    if not quota:
        counts = {archetype: 0 for archetype in Archetype}

    observables: list[Observable] = []
    trips: list[int] = []
    leads: list[int] = []
    stays: list[int] = []
    parties: list[tuple[int, int]] = []

    day_weights = arrival_rates()

    for _ in range(target):
        stay_date = rng.choices(
            list(range(1, HORIZON_DAYS + 1)), weights=list(day_weights), k=1
        )[0]
        lead = _sample_lead(rng, stay_date)
        nights = _sample_window(rng, TRIP_LENGTHS)
        nights = min(nights, HORIZON_DAYS - stay_date + 1)
        adults, children = rng.choices(
            [(a, c) for a, c, _ in OCCUPANCIES],
            weights=[w for _, _, w in OCCUPANCIES],
            k=1,
        )[0]
        leads.append(lead)
        stays.append(stay_date)
        trips.append(nights)
        parties.append((adults, children))
        observables.append(Observable(lead_days=lead, nights=nights, adults=adults, children=children))

    posteriors = [archetypes(observable, PAPER_PRIORS) for observable in observables]
    if quota:
        archetype_list = _quota_assign(posteriors, counts, rng)
    else:
        archetype_list = [
            rng.choices(
                list(Archetype),
                weights=[posterior[archetype] for archetype in Archetype],
                k=1,
            )[0]
            for posterior in posteriors
        ]

    loyalty_pool: list[LoyaltyTier] = []
    for tier, count in LOYALTY_COUNTS.items():
        loyalty_pool.extend([LoyaltyTier(tier)] * round(count * target / 112))
    while len(loyalty_pool) < target:
        loyalty_pool.append(LoyaltyTier.LOW)
    loyalty_pool = loyalty_pool[:target]
    rng.shuffle(loyalty_pool)

    agents: list[Agent] = []
    for index in range(target):
        adults, children = parties[index]
        agents.append(
            Agent(
                index=index,
                stay_date=stays[index],
                book_time=stays[index] - leads[index],
                lead_days=leads[index],
                nights=trips[index],
                adults=adults,
                children=children,
                archetype=archetype_list[index],
                loyalty=loyalty_pool[index],
            )
        )
    return tuple(agents)
