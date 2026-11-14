"""Simulation environment for the ICWS 2026 reference design (R5).

Implements Algorithm 1 input line 1: room categories R, the inventory matrix
A[c, d], the external demand signal M, the arrival intensity of equation 18,
and the two policy families of section IV.A.2.

Evidence grade. Values marked PAPER are stated in Majidi et al. (ICWS 2026);
values marked ASSUMPTION are not published and exist only so the reference
implementation runs. Per proposal-methodology-v0.7 section 5.13 this is a
benchmark harness, not a replication claim: no Walkerhill conclusion may rest
on these numbers until recalibration.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Protocol

from .icws_reference import dynamic_price, reference_price

# PAPER: 31-day horizon, January 2026 case study.
HORIZON_DAYS = 31

# PAPER: 36-room property inside a 2501-room regional market.
HOTEL_ROOMS = 36
REGIONAL_ROOMS = 2501
FAIR_SHARE = HOTEL_ROOMS / REGIONAL_ROOMS

# PAPER: the case study instantiates 112 agents per run.
TARGET_AGENTS = 112


@dataclass(frozen=True)
class RoomCategory:
    """One row of the paper's Table III.

    ``base_price`` and ``quality`` are ASSUMPTIONS: Table III publishes units,
    occupancy and features but no rates. The ladder is set so that the
    population-weighted mean sits near the paper's reported static ADR.
    """

    code: str
    name: str
    max_occupancy: int
    units: int
    features: str
    base_price: float
    quality: float


# PAPER: 13 categories, unit counts and features from Table III.
# The unit counts sum to 35; the paper describes a 36-room property, so one
# unit is unaccounted for in the published table.
CATEGORIES: tuple[RoomCategory, ...] = (
    RoomCategory("C01", "Downstairs 1 Bedroom Unit", 4, 2, "ground floor, no lake view, kitchenette", 190.0, 20.0),
    RoomCategory("C02", "Downstairs 1 Bedroom Unit A", 4, 2, "ground floor, partial lake view", 195.0, 25.0),
    RoomCategory("C03", "Family Unit", 4, 4, "up/downstairs, lake view option, 2 singles", 210.0, 35.0),
    RoomCategory("C04", "Ground Floor Double Studio Accessible", 2, 1, "wheelchair-accessible wet floor shower", 160.0, 0.0),
    RoomCategory("C05", "Ground Floor Double Studio Spa", 2, 1, "double spa bath, walk-in shower", 180.0, 10.0),
    RoomCategory("C06", "Ground Floor Studio", 2, 5, "queen plus single, shower over bath", 170.0, 5.0),
    RoomCategory("C07", "Lake View Studio King Bed", 2, 4, "lake-facing windows, super king", 205.0, 25.0),
    RoomCategory("C08", "Upstairs Lakeview 1 Bedroom Unit", 4, 4, "lake view, spa bath option", 220.0, 40.0),
    RoomCategory("C09", "One Bedroom Suite with Spa", 4, 2, "partial lake view, double spa bath", 235.0, 50.0),
    RoomCategory("C10", "Queen Spa Studio", 2, 2, "upstairs, lake view, double spa bath", 215.0, 35.0),
    RoomCategory("C11", "Upstairs 2 Bedroom Unit", 5, 1, "king plus queen plus sofa bed", 250.0, 60.0),
    RoomCategory("C12", "Upstairs 3 Bedroom Unit", 6, 1, "two queens, two king singles, spa", 270.0, 75.0),
    RoomCategory("C13", "Upstairs Studio", 3, 6, "partial lake view, queen plus single", 185.0, 15.0),
)

CATEGORY_CODES: tuple[str, ...] = tuple(category.code for category in CATEGORIES)
CATEGORY_BY_CODE: dict[str, RoomCategory] = {category.code: category for category in CATEGORIES}

# ASSUMPTION: competitor daily mean sits 6% above our static rate, which
# reproduces the paper's "average paid price 5.9% below competitor mean".
COMPETITOR_MARKUP = 1.06

COMPETITOR_PRICE: dict[str, float] = {
    category.code: category.base_price * COMPETITOR_MARKUP for category in CATEGORIES
}

# ASSUMPTION: page-view proxy for market demand E_d (paper Figure 1 shape).
DEMAND_BASE = 240.0


def market_demand(day: int) -> float:
    """E_d: market demand proxy. ASSUMPTION; the paper plots the fitted series."""
    if not 1 <= day <= HORIZON_DAYS:
        raise ValueError(f"day must lie in 1..{HORIZON_DAYS}")
    demand = DEMAND_BASE
    if day % 7 in (5, 6):
        demand *= 1.25
    if 18 <= day <= 26:
        demand *= 1.40
    return demand


def poisson(rng: random.Random, rate: float) -> int:
    """Knuth sampler; the normal approximation covers the large-rate tail."""
    if rate < 0.0:
        raise ValueError("rate must be non-negative")
    if rate == 0.0:
        return 0
    if rate > 30.0:
        return max(0, int(round(rng.gauss(rate, math.sqrt(rate)))))
    limit = math.exp(-rate)
    draws = 0
    product = 1.0
    while True:
        product *= rng.random()
        if product <= limit:
            return draws
        draws += 1


def gamma_for_target(target: int = TARGET_AGENTS) -> float:
    """Calibration constant of equation 18, fitted so E[sum N_d] = target."""
    total = sum(market_demand(day) for day in range(1, HORIZON_DAYS + 1))
    return target / (FAIR_SHARE * total)


def arrival_rates(gamma: float | None = None) -> tuple[float, ...]:
    """lambda_d = gamma * rho * E_d, indexed from day 1."""
    factor = gamma if gamma is not None else gamma_for_target()
    return tuple(factor * FAIR_SHARE * market_demand(day) for day in range(1, HORIZON_DAYS + 1))


@dataclass
class Inventory:
    """A[c, d]: rooms left per category per stay date."""

    units: dict[str, int] = field(default_factory=lambda: {c.code: c.units for c in CATEGORIES})
    booked: dict[tuple[str, int], int] = field(default_factory=dict)

    def available(self, category: str, stay_date: int) -> int:
        return self.units[category] - self.booked.get((category, stay_date), 0)

    def can_fit(self, category: str, stay_start: int, nights: int) -> bool:
        return all(self.available(category, stay_start + offset) > 0 for offset in range(nights))

    def take(self, category: str, stay_start: int, nights: int) -> None:
        if not self.can_fit(category, stay_start, nights):
            raise ValueError(f"{category} cannot fit {nights} nights from {stay_start}")
        for offset in range(nights):
            key = (category, stay_start + offset)
            self.booked[key] = self.booked.get(key, 0) + 1

    def ratio(self, category: str) -> float:
        """rho_c,t of equation 20: category utilisation across the horizon."""
        capacity = self.units[category] * HORIZON_DAYS
        sold = sum(count for (cat, _), count in self.booked.items() if cat == category)
        return sold / capacity


class PricingPolicy(Protocol):
    """pi(s_t): posted nightly rate for one category."""

    name: str

    def price(self, category: str, occupancy_ratio: float) -> float: ...


@dataclass(frozen=True)
class StaticPolicy:
    """Equation 19: the historical mean rate, held flat."""

    name: str = "static"

    def price(self, category: str, occupancy_ratio: float) -> float:
        return CATEGORY_BY_CODE[category].base_price


@dataclass(frozen=True)
class DynamicPolicy:
    """Equations 21-22: base = competitor mean, occupancy multiplier."""

    name: str = "dynamic"

    def price(self, category: str, occupancy_ratio: float) -> float:
        return dynamic_price(COMPETITOR_PRICE[category], occupancy_ratio)


def reference_prices(alpha: float = 0.5) -> dict[str, float]:
    """Equation 6. ASSUMPTION: the paper fixes alpha at an undisclosed value."""
    return {
        category.code: reference_price(
            category.base_price, COMPETITOR_PRICE[category.code], alpha
        )
        for category in CATEGORIES
    }


def total_capacity_room_nights() -> int:
    return sum(category.units for category in CATEGORIES) * HORIZON_DAYS
