"""Tests for the ICWS reference engine (environment, agents, backend, simulation)."""
from __future__ import annotations

import random
import unittest

from .icws_agents import (
    ARCHETYPE_PROMPT,
    LOYALTY_COUNTS,
    build_agents,
)
from .icws_backend import (
    MIN_QUALITY,
    QUALITY_SIGNAL,
    SCALE,
    WILLINGNESS,
    RuleBasedBackend,
    UtilityBackend,
)
from .icws_env import (
    CATEGORY_BY_CODE,
    CATEGORY_CODES,
    COMPETITOR_PRICE,
    HORIZON_DAYS,
    HOTEL_ROOMS,
    Inventory,
    DynamicPolicy,
    StaticPolicy,
    arrival_rates,
    reference_prices,
    total_capacity_room_nights,
)
from .icws_prompt import DayContext, build_prompt, parse_decisions
from .icws_reference import PAPER_PRIORS, Archetype, dynamic_price, reference_price
from .icws_sim import compare, simulate


def _context(agents, day: int = 1, policy=None, inventory=None) -> DayContext:
    inventory = inventory if inventory is not None else Inventory()
    pricing = policy if policy is not None else StaticPolicy()
    prices = {code: pricing.price(code, inventory.ratio(code)) for code in CATEGORY_CODES}
    availability = {
        agent.index: tuple(
            code
            for code in CATEGORY_CODES
            if inventory.can_fit(code, agent.stay_date, agent.nights)
        )
        for agent in agents
    }
    return DayContext(
        day=day,
        prices=prices,
        competitor_prices=dict(COMPETITOR_PRICE),
        reference_prices=reference_prices(),
        categories=CATEGORY_CODES,
        agents=tuple(agents),
        availability=availability,
    )


class EnvironmentTest(unittest.TestCase):
    def test_static_price_is_base_rate(self) -> None:
        policy = StaticPolicy()
        for code in CATEGORY_CODES:
            self.assertEqual(policy.price(code, 0.0), CATEGORY_BY_CODE[code].base_price)

    def test_dynamic_price_follows_occupancy_multiplier(self) -> None:
        competitor = COMPETITOR_PRICE["C07"]
        self.assertAlmostEqual(dynamic_price(competitor, 0.0), 0.8 * competitor)
        self.assertAlmostEqual(dynamic_price(competitor, 0.5), competitor)
        self.assertAlmostEqual(dynamic_price(competitor, 1.0), 1.2 * competitor)
        self.assertLess(dynamic_price(competitor, 0.0), dynamic_price(competitor, 0.9))

    def test_reference_price_lies_between_base_and_competitor(self) -> None:
        for code in CATEGORY_CODES:
            base = CATEGORY_BY_CODE[code].base_price
            competitor = COMPETITOR_PRICE[code]
            blended = reference_price(base, competitor, 0.5)
            self.assertGreaterEqual(blended, min(base, competitor))
            self.assertLessEqual(blended, max(base, competitor))

    def test_arrival_rates_sum_to_target(self) -> None:
        self.assertAlmostEqual(sum(arrival_rates()), 112.0, places=6)

    def test_inventory_blocks_partial_stays(self) -> None:
        inventory = Inventory()
        inventory.take("C04", 5, 1)
        self.assertFalse(inventory.can_fit("C04", 5, 1))
        self.assertTrue(inventory.can_fit("C04", 6, 1))
        with self.assertRaises(ValueError):
            inventory.take("C04", 5, 1)

    def test_capacity_matches_room_count(self) -> None:
        self.assertEqual(total_capacity_room_nights(), 35 * HORIZON_DAYS)
        self.assertEqual(HOTEL_ROOMS, 36)


class AgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.agents = build_agents(random.Random(11))

    def test_archetype_counts_match_paper_priors(self) -> None:
        counts = {archetype: 0 for archetype in Archetype}
        for agent in self.agents:
            counts[agent.archetype] += 1
        for archetype, prior in PAPER_PRIORS.items():
            self.assertEqual(counts[archetype], round(prior * 112))

    def test_loyalty_counts_match_paper(self) -> None:
        counts: dict[str, int] = {}
        for agent in self.agents:
            counts[agent.loyalty.value] = counts.get(agent.loyalty.value, 0) + 1
        for tier, expected in LOYALTY_COUNTS.items():
            self.assertEqual(counts[tier], expected)

    def test_every_archetype_has_a_prompt(self) -> None:
        self.assertEqual(set(ARCHETYPE_PROMPT), set(Archetype))
        for prompt in ARCHETYPE_PROMPT.values():
            self.assertGreater(len(prompt), 200)

    def test_trip_lengths_fit_inside_the_horizon(self) -> None:
        for agent in self.agents:
            self.assertGreaterEqual(agent.nights, 1)
            self.assertLessEqual(agent.stay_date + agent.nights - 1, HORIZON_DAYS)
            self.assertGreaterEqual(agent.book_time, 1)
            self.assertLess(agent.book_time, agent.stay_date + 1)


class UtilityBackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.agents = build_agents(random.Random(12))
        cls.backend = UtilityBackend()

    def _luxury(self):
        return next(agent for agent in self.agents if agent.archetype is Archetype.LUXURY)

    def test_luxury_excludes_low_quality_categories(self) -> None:
        agent = self._luxury()
        options = self.backend.utilities(agent, _context([agent]))
        floor = MIN_QUALITY[Archetype.LUXURY]
        for code in options:
            if code == "none":
                continue
            self.assertGreaterEqual(CATEGORY_BY_CODE[code].quality, floor)

    def test_quality_signal_punishes_deep_discounts(self) -> None:
        agent = self._luxury()
        static = self.backend.utilities(agent, _context([agent], policy=StaticPolicy()))
        dynamic = self.backend.utilities(agent, _context([agent], policy=DynamicPolicy()))
        best_static = max(value for code, value in static.items() if code != "none")
        best_dynamic = max(value for code, value in dynamic.items() if code != "none")
        self.assertGreater(QUALITY_SIGNAL[Archetype.LUXURY], 0.0)
        self.assertLess(best_dynamic, best_static)

    def test_decisions_are_reproducible(self) -> None:
        context = _context(self.agents)
        first, _ = self.backend.decide(context, random.Random(99))
        second, _ = self.backend.decide(context, random.Random(99))
        self.assertEqual(first, second)

    def test_scale_and_willingness_cover_all_archetypes(self) -> None:
        self.assertEqual(set(SCALE), set(Archetype))
        self.assertEqual(set(WILLINGNESS), set(Archetype))

    def test_demand_slopes_down_at_the_agent_level(self) -> None:
        agent = self.agents[0]
        context = _context([agent])
        cheap = DayContext(
            day=context.day,
            prices={code: price * 0.8 for code, price in context.prices.items()},
            competitor_prices=context.competitor_prices,
            reference_prices=context.reference_prices,
            categories=context.categories,
            agents=context.agents,
            availability=context.availability,
        )
        expensive = DayContext(
            day=context.day,
            prices={code: price * 1.2 for code, price in context.prices.items()},
            competitor_prices=context.competitor_prices,
            reference_prices=context.reference_prices,
            categories=context.categories,
            agents=context.agents,
            availability=context.availability,
        )
        cheap_best = max(
            value for code, value in self.backend.utilities(agent, cheap).items() if code != "none"
        )
        expensive_best = max(
            value
            for code, value in self.backend.utilities(agent, expensive).items()
            if code != "none"
        )
        self.assertGreater(cheap_best, expensive_best)

    def test_rule_baseline_books_only_below_reservation(self) -> None:
        backend = RuleBasedBackend()
        context = _context(self.agents)
        decisions, _ = backend.decide(context, random.Random(5))
        by_index = {agent.index: agent for agent in self.agents}
        for decision in decisions:
            if decision.category is None:
                continue
            agent = by_index[decision.agent_index]
            reference = context.reference_prices[decision.category]
            preference = 1.0 + CATEGORY_BY_CODE[decision.category].quality / 200.0
            multiplier = {"low": 1.0, "medium": 1.05, "high": 1.10}[agent.loyalty.value]
            ceiling = backend.tolerance[agent.archetype] * reference * multiplier * preference
            self.assertLessEqual(context.prices[decision.category], ceiling)


class PromptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.agents = build_agents(random.Random(13))[:3]
        cls.context = _context(cls.agents)

    def test_prompt_lists_archetypes_and_customers(self) -> None:
        prompt = build_prompt(self.context)
        for archetype in Archetype:
            self.assertIn(archetype.value, prompt)
        self.assertIn("OUTPUT_SCHEMA", prompt)
        for agent in self.agents:
            self.assertIn(f'"agent_id": {agent.index}', prompt)

    def test_invalid_json_falls_back_to_no_booking(self) -> None:
        decisions, invalid = parse_decisions("not json", self.context)
        self.assertEqual(invalid, len(self.agents))
        self.assertTrue(all(decision.category is None for decision in decisions))

    def test_unknown_category_is_rejected(self) -> None:
        raw = '[{"agent_id": 0, "choice": "C99", "reason": "x"}]'
        decisions, invalid = parse_decisions(raw, self.context)
        self.assertGreaterEqual(invalid, 1)
        self.assertIsNone(decisions[0].category)

    def test_missing_agent_slot_is_counted(self) -> None:
        raw = '[{"agent_id": 0, "choice": "C04", "reason": "x"}]'
        decisions, invalid = parse_decisions(raw, self.context)
        self.assertEqual(len(decisions), len(self.agents))
        self.assertEqual(decisions[0].category, "C04")
        self.assertEqual(invalid, len(self.agents) - 1)


class SimulationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.agents = build_agents(random.Random(2026))
        cls.backend = UtilityBackend()
        cls.static = simulate(StaticPolicy(), cls.agents, cls.backend, 1026)
        cls.dynamic = simulate(DynamicPolicy(), cls.agents, cls.backend, 1026)
        cls.payload = compare(StaticPolicy(), DynamicPolicy(), reps=3, seed=2026)

    def test_no_category_is_oversold(self) -> None:
        by_index = {agent.index: agent for agent in self.agents}
        for result in (self.static, self.dynamic):
            taken: dict[tuple[str, int], int] = {}
            for index, category in result.booked.items():
                if category is None:
                    continue
                agent = by_index[index]
                for offset in range(agent.nights):
                    key = (category, agent.stay_date + offset)
                    taken[key] = taken.get(key, 0) + 1
            for (category, _), count in taken.items():
                self.assertLessEqual(count, CATEGORY_BY_CODE[category].units)

    def test_room_nights_stay_within_capacity(self) -> None:
        self.assertLessEqual(self.dynamic.room_nights, total_capacity_room_nights())

    def test_result_1_direction(self) -> None:
        self.assertGreater(self.dynamic.conversion, self.static.conversion)
        self.assertGreater(self.dynamic.revenue, self.static.revenue)
        self.assertLess(self.dynamic.adr, self.static.adr)
        self.assertGreater(self.dynamic.room_nights, self.static.room_nights)

    def test_result_2_luxury_reversal(self) -> None:
        luxury = self.payload["result_2"]["archetype"][Archetype.LUXURY.value]
        self.assertGreater(luxury["conversion_a"], luxury["conversion_b"])
        self.assertGreater(self.payload["result_1"]["conversion"]["delta"], 0.0)

    def test_paired_effect_is_positive_in_most_replications(self) -> None:
        self.assertGreater(self.payload["delta_v"]["sign_share"], 0.9)
        self.assertGreater(self.payload["delta_v"]["ci_low"], 0.0)

    def test_regularity_one_downward_sloping_demand(self) -> None:
        regularities = self.payload["regularities"]
        self.assertGreater(regularities["book_only_dynamic"], regularities["book_only_static"])
        # The published multiplier keeps the dynamic rate above the static rate
        # once category occupancy passes roughly 0.35, because the dynamic base
        # is the competitor mean. So the aggregate share of cheaper bookings is
        # a weak proxy; the mechanism itself is checked at agent level below.
        self.assertGreater(regularities["cheaper_share"], 0.5)

    def test_loyalty_is_monotone_under_dynamic_pricing(self) -> None:
        loyalty = self.payload["result_2"]["loyalty"]
        self.assertGreaterEqual(loyalty["high"]["conversion_b"], loyalty["low"]["conversion_b"])

    def test_invalid_response_counter_starts_clean(self) -> None:
        self.assertEqual(self.static.invalid_responses, 0)
        self.assertEqual(self.dynamic.invalid_responses, 0)


if __name__ == "__main__":
    unittest.main()
