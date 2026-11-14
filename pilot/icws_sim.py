"""Algorithm 1 (policy evaluation) and Algorithm 2 (paired comparison).

Result 1 is the aggregate comparison of section IV.B.3: revenue, ADR, RevPAR,
conversion and room nights for two policies, plus the paired mean effect
Delta V with its variance. Result 2 is the segment decomposition of section
IV.B.2, where an aggregate gain masks a luxury decline. Both are computed from
the same paired population, as Algorithm 2 requires.

The numbers this module prints come from a deterministic decision backend. They
show that the engine and the accounting work and that the two reported patterns
are reachable; they are not evidence about LLM behaviour.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass, field

from .icws_agents import ARCHETYPE_LABEL, Agent, LoyaltyTier, build_agents
from .icws_backend import Backend, LLMBackend, RuleBasedBackend, UtilityBackend
from .icws_env import (
    CATEGORY_CODES,
    COMPETITOR_PRICE,
    HORIZON_DAYS,
    HOTEL_ROOMS,
    Inventory,
    DynamicPolicy,
    PricingPolicy,
    StaticPolicy,
    reference_prices,
)
from .icws_llm import ConfigError
from .icws_prompt import (
    DayContext,
    build_day_suffix,
    build_prompt,
    build_stable_prefix,
    parse_decisions,
)
from .icws_reference import Archetype

REVPAR_DENOMINATOR = HOTEL_ROOMS * HORIZON_DAYS


@dataclass
class SimulationResult:
    revenue: float = 0.0
    room_nights: int = 0
    bookings: int = 0
    agents: int = 0
    invalid_responses: int = 0
    by_archetype: dict[str, dict[str, float]] = field(default_factory=dict)
    by_loyalty: dict[str, dict[str, float]] = field(default_factory=dict)
    booked: dict[int, str | None] = field(default_factory=dict)
    paid: dict[int, float] = field(default_factory=dict)

    @property
    def conversion(self) -> float:
        return self.bookings / self.agents if self.agents else 0.0

    @property
    def adr(self) -> float:
        return self.revenue / self.room_nights if self.room_nights else 0.0

    @property
    def revpar(self) -> float:
        return self.revenue / REVPAR_DENOMINATOR

    @property
    def occupancy(self) -> float:
        return self.room_nights / REVPAR_DENOMINATOR


def _empty_segment() -> dict[str, float]:
    return {"arrivals": 0.0, "bookings": 0.0, "revenue": 0.0, "room_nights": 0.0}


def _record(
    result: SimulationResult,
    inventory: Inventory,
    prices: dict[str, float],
    agent: Agent,
    category: str,
) -> None:
    inventory.take(category, agent.stay_date, agent.nights)
    price = prices[category]
    earned = price * agent.nights
    result.revenue += earned
    result.room_nights += agent.nights
    result.bookings += 1
    result.booked[agent.index] = category
    result.paid[agent.index] = price
    archetype = result.by_archetype[agent.archetype.value]
    archetype["bookings"] += 1
    archetype["revenue"] += earned
    archetype["room_nights"] += agent.nights
    loyalty = result.by_loyalty[agent.loyalty.value]
    loyalty["bookings"] += 1
    loyalty["revenue"] += earned
    loyalty["room_nights"] += agent.nights


def simulate(
    policy: PricingPolicy,
    agents: Sequence[Agent],
    backend: Backend,
    seed: int = 0,
    decision_passes: int = 3,
) -> SimulationResult:
    """Algorithm 1 phases 3-4.

    The paper batches one model call per day, so agents inside a batch cannot
    see each other's choices. When two of them claim the last unit, the loser
    must not be recorded as a lost sale: it re-decides against the remaining
    inventory. ``decision_passes`` bounds that retry. A real model run should
    keep the published one-call-per-day budget by passing ``decision_passes=1``.
    """
    rng = random.Random(seed)
    inventory = Inventory()
    schedule: dict[int, list[Agent]] = {}
    for agent in agents:
        schedule.setdefault(agent.book_time, []).append(agent)

    result = SimulationResult(agents=len(agents))
    result.by_archetype = {archetype.value: _empty_segment() for archetype in Archetype}
    result.by_loyalty = {tier.value: _empty_segment() for tier in LoyaltyTier}
    for agent in agents:
        result.by_archetype[agent.archetype.value]["arrivals"] += 1
        result.by_loyalty[agent.loyalty.value]["arrivals"] += 1

    for day in range(1, HORIZON_DAYS + 1):
        active = schedule.get(day)
        if not active:
            continue
        pending = list(active)
        rng.shuffle(pending)
        prices = {code: policy.price(code, inventory.ratio(code)) for code in CATEGORY_CODES}
        for _ in range(max(1, decision_passes)):
            if not pending:
                break
            availability = {
                agent.index: tuple(
                    code
                    for code in CATEGORY_CODES
                    if inventory.can_fit(code, agent.stay_date, agent.nights)
                )
                for agent in pending
            }
            context = DayContext(
                day=day,
                prices=prices,
                competitor_prices=dict(COMPETITOR_PRICE),
                reference_prices=reference_prices(),
                categories=CATEGORY_CODES,
                agents=tuple(pending),
                availability=availability,
            )
            decisions, invalid = backend.decide(context, rng)
            result.invalid_responses += invalid
            contested: list[Agent] = []
            for agent, decision in zip(pending, decisions):
                category = decision.category
                if category is None:
                    result.booked[agent.index] = None
                elif inventory.can_fit(category, agent.stay_date, agent.nights):
                    _record(result, inventory, prices, agent, category)
                else:
                    contested.append(agent)
            pending = contested
        for agent in pending:
            result.booked[agent.index] = None
    return result


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _sd(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = _mean(values)
    return math.sqrt(sum((value - mean) ** 2 for value in values) / (len(values) - 1))


def _regularities(runs: Sequence[tuple[SimulationResult, SimulationResult]]) -> dict[str, object]:
    only_dynamic = only_static = both = cheaper = 0
    below_competitor = bookings_checked = 0
    for static, dynamic in runs:
        for index, static_choice in static.booked.items():
            dynamic_choice = dynamic.booked.get(index)
            if dynamic_choice is not None and static_choice is None:
                only_dynamic += 1
            elif static_choice is not None and dynamic_choice is None:
                only_static += 1
            elif static_choice is not None and dynamic_choice is not None:
                both += 1
                if dynamic.paid[index] < static.paid[index]:
                    cheaper += 1
        for result in (static, dynamic):
            for index, choice in result.booked.items():
                if choice is None:
                    continue
                bookings_checked += 1
                if result.paid[index] < COMPETITOR_PRICE[choice]:
                    below_competitor += 1
    return {
        "book_only_dynamic": only_dynamic,
        "book_only_static": only_static,
        "book_both": both,
        "cheaper_under_dynamic": cheaper,
        "cheaper_share": cheaper / both if both else 0.0,
        "bookings_below_competitor_share": below_competitor / bookings_checked if bookings_checked else 0.0,
    }


def compare(
    policy_a: PricingPolicy,
    policy_b: PricingPolicy,
    reps: int = 10,
    seed: int = 2026,
    backend: Backend | None = None,
    decision_passes: int = 3,
) -> dict[str, object]:
    """Algorithm 2: N paired replications on a fixed population per replication."""
    engine = backend if backend is not None else UtilityBackend()
    deltas: list[float] = []
    runs: list[tuple[SimulationResult, SimulationResult]] = []
    for replication in range(reps):
        agents = build_agents(random.Random(seed + replication))
        decision_seed = seed + 1000 + replication  # common random numbers
        result_a = simulate(policy_a, agents, engine, decision_seed, decision_passes)
        result_b = simulate(policy_b, agents, engine, decision_seed, decision_passes)
        deltas.append(result_b.revenue - result_a.revenue)
        runs.append((result_a, result_b))

    mean_delta = _mean(deltas)
    sd_delta = _sd(deltas)
    half_width = 1.96 * sd_delta / math.sqrt(len(deltas)) if len(deltas) > 1 else 0.0

    def metric(name: str) -> dict[str, float]:
        left = [getattr(a, name) for a, _ in runs]
        right = [getattr(b, name) for _, b in runs]
        return {"a": _mean(left), "b": _mean(right), "delta": _mean(right) - _mean(left)}

    segments = {}
    for archetype in Archetype:
        left = [a.by_archetype[archetype.value] for a, _ in runs]
        right = [b.by_archetype[archetype.value] for _, b in runs]
        arrivals = _mean([row["arrivals"] for row in left])
        bookings_a = _mean([row["bookings"] for row in left])
        bookings_b = _mean([row["bookings"] for row in right])
        segments[archetype.value] = {
            "label": ARCHETYPE_LABEL[archetype],
            "arrivals": arrivals,
            "conversion_a": bookings_a / arrivals if arrivals else 0.0,
            "conversion_b": bookings_b / arrivals if arrivals else 0.0,
            "revenue_a": _mean([row["revenue"] for row in left]),
            "revenue_b": _mean([row["revenue"] for row in right]),
        }

    loyalty = {}
    for tier in LoyaltyTier:
        left = [a.by_loyalty[tier.value] for a, _ in runs]
        right = [b.by_loyalty[tier.value] for _, b in runs]
        arrivals = _mean([row["arrivals"] for row in left])
        loyalty[tier.value] = {
            "conversion_a": _mean([row["bookings"] for row in left]) / arrivals if arrivals else 0.0,
            "conversion_b": _mean([row["bookings"] for row in right]) / arrivals if arrivals else 0.0,
        }

    return {
        "replications": reps,
        "policy_a": policy_a.name,
        "policy_b": policy_b.name,
        "backend": engine.name,
        "delta_v": {
            "mean": mean_delta,
            "sd": sd_delta,
            "ci_low": mean_delta - half_width,
            "ci_high": mean_delta + half_width,
            "sign_share": sum(1 for delta in deltas if delta > 0) / len(deltas),
        },
        "result_1": {
            "conversion": metric("conversion"),
            "revenue": metric("revenue"),
            "adr": metric("adr"),
            "revpar": metric("revpar"),
            "room_nights": metric("room_nights"),
            "bookings": metric("bookings"),
            "occupancy": metric("occupancy"),
        },
        "result_2": {"archetype": segments, "loyalty": loyalty},
        "regularities": _regularities(runs),
    }


def _dry_run(reps: int, seed: int) -> int:
    """Report prompt sizes and the call bill without contacting a provider."""
    prefix = build_stable_prefix()
    agents = build_agents(random.Random(seed))
    suffix_chars: list[int] = []
    for policy in (StaticPolicy(), DynamicPolicy()):
        inventory = Inventory()
        prices = {code: policy.price(code, inventory.ratio(code)) for code in CATEGORY_CODES}
        for day in range(1, HORIZON_DAYS + 1):
            active = [agent for agent in agents if agent.book_time == day]
            if not active:
                continue
            context = DayContext(
                day=day,
                prices=prices,
                competitor_prices=dict(COMPETITOR_PRICE),
                reference_prices=reference_prices(),
                categories=CATEGORY_CODES,
                agents=tuple(active),
                availability={agent.index: CATEGORY_CODES for agent in active},
            )
            suffix_chars.append(len(build_day_suffix(context)))
    calls = 2 * reps * HORIZON_DAYS
    mean_suffix = sum(suffix_chars) / len(suffix_chars) if suffix_chars else 0.0
    print(f"고정 접두부 {len(prefix):,}자 (약 {len(prefix) // 4:,} 토큰) — 매 호출 동일, 캐시 대상")
    print(f"일별 가변부 평균 {mean_suffix:,.0f}자 (약 {int(mean_suffix) // 4:,} 토큰)")
    print(f"호출 수 {calls:,} = 31일 x 2정책 x {reps}회 반복")
    print(f"총 입력 추정 {(len(prefix) + int(mean_suffix)) * calls / 4 / 1_000_000:.2f}M 토큰")
    print(f"캐시 대상 접두부 {len(prefix) * calls / 4 / 1_000_000:.2f}M 토큰 (Kimi 캐시 읽기 단가 적용)")
    print("캐시 TTL 5분 — 모델명이나 reasoning effort를 바꾸면 캐시가 깨짐")
    print("네트워크 호출 없음 (--dry-run)")
    return 0


def _pct(value: float) -> str:
    return f"{value * 100:.1f}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ICWS 2026 reference engine")
    parser.add_argument("--reps", type=int, default=10)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--backend", choices=("utility", "rule", "llm"), default="utility")
    parser.add_argument("--max-calls", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument(
        "--probe-archetypes",
        type=int,
        default=None,
        metavar="K",
        help="probe only: build a balanced batch of K agents per archetype so "
        "segment-level price response is measurable",
    )
    parser.add_argument(
        "--probe-scales",
        type=float,
        nargs="+",
        default=None,
        help="probe only: multiply our and competitor prices by each factor, "
        "holding the relative position fixed, to expose the model's implicit ceiling",
    )
    parser.add_argument(
        "--prompt-variant",
        choices=("paper", "outside_option"),
        default="paper",
        help="paper = archetype text only; outside_option = our explicit decline clause",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--vs-paper", action="store_true")
    args = parser.parse_args(argv)

    if args.dry_run:
        return _dry_run(args.reps, args.seed)

    if args.probe:
        try:
            budget = len(args.probe_scales) + 1 if args.probe_scales else 2
            probe = LLMBackend.from_env(
                max_calls=budget,
                prompt_variant=args.prompt_variant,
                debug_usage=True,
            )
        except ConfigError as error:
            print(f"설정 오류: {error}")
            return 2
        agents = build_agents(random.Random(args.seed))
        if args.probe_archetypes:
            # A simulation day holds ten customers, which is too few to read a
            # segment response. Balance the batch so each archetype gets K seats.
            active = [
                agent
                for archetype in Archetype
                for agent in [a for a in agents if a.archetype is archetype][: args.probe_archetypes]
            ]
            first_day = 1
        else:
            first_day = min(agent.book_time for agent in agents)
            active = [agent for agent in agents if agent.book_time == first_day]
        policy = StaticPolicy()
        prices = {code: policy.price(code, 0.0) for code in CATEGORY_CODES}
        context = DayContext(
            day=first_day,
            prices=prices,
            competitor_prices=dict(COMPETITOR_PRICE),
            reference_prices=reference_prices(),
            categories=CATEGORY_CODES,
            agents=tuple(active),
            availability={agent.index: CATEGORY_CODES for agent in active},
        )
        print(f"모델 {probe.client.config.model}, day {first_day}, 고객 {len(active)}명")
        print(f"프롬프트 변형 {args.prompt_variant}")

        if args.probe_scales:
            archetype_of = {agent.index: agent.archetype for agent in active}
            order = [archetype for archetype in Archetype]
            header = "가격 배율 " + "  ".join(f"{ARCHETYPE_LABEL[a]:>6}" for a in order) + "   전체  무효"
            print(header)
            for scale in args.probe_scales:
                scaled = DayContext(
                    day=context.day,
                    prices={code: value * scale for code, value in context.prices.items()},
                    competitor_prices={
                        code: value * scale for code, value in context.competitor_prices.items()
                    },
                    reference_prices=context.reference_prices,
                    categories=context.categories,
                    agents=context.agents,
                    availability=context.availability,
                )
                raw = probe.client.complete(build_prompt(scaled, args.prompt_variant))
                decisions, invalid = parse_decisions(raw, scaled)
                cells = []
                for archetype in order:
                    seats = [agent for agent in active if agent.archetype is archetype]
                    booked = sum(
                        1
                        for decision in decisions
                        if decision.category and archetype_of.get(decision.agent_index) is archetype
                    )
                    cells.append(f"{booked}/{len(seats)}".rjust(6))
                booked_total = sum(1 for decision in decisions if decision.category)
                print(f"x{scale:<8.1f}" + "  ".join(cells) + f"  {booked_total}/{len(active)}   {invalid}")
            print(probe.client.usage.summary())
            return 0

        prompt = build_prompt(context, args.prompt_variant)
        # Two identical calls: the first writes the provider cache, the second
        # is the only one that can read it back. One call proves nothing.
        first = probe.client.complete(prompt)
        second = probe.client.complete(prompt)
        decisions, invalid = parse_decisions(second, context)
        print(f"프롬프트 길이 {len(prompt)}자")
        print(probe.client.usage.summary())
        print(f"파싱 무효 {invalid}건, 예약 {sum(1 for d in decisions if d.category)}건")
        print("2차 응답 앞부분:", second[:300].replace(chr(10), " "))
        return 0

    if args.backend == "llm":
        try:
            engine: Backend = LLMBackend.from_env(
                max_calls=args.max_calls, prompt_variant=args.prompt_variant
            )
        except ConfigError as error:
            print(f"설정 오류: {error}")
            print("예: export OLLAMA_API_KEY=...  (모델 기본값 kimi-k3.1-pro)")
            return 2
        passes = 1
    elif args.backend == "rule":
        engine = RuleBasedBackend()
        passes = 3
    else:
        engine = UtilityBackend()
        passes = 3
    payload = compare(
        StaticPolicy(), DynamicPolicy(), args.reps, args.seed, engine, passes
    )

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    first = payload["result_1"]
    delta = payload["delta_v"]
    print(f"backend {payload['backend']}, replications {payload['replications']}, seed {args.seed}")
    print()
    print("결과 1: 집계 정책 비교 (동적 - 정적)")
    print(f"{'지표':<16}{'정적':>12}{'동적':>12}{'변화':>12}")
    rows = (
        ("전환율 (%)", "conversion", True),
        ("매출", "revenue", False),
        ("ADR", "adr", False),
        ("RevPAR", "revpar", False),
        ("객실숙박", "room_nights", False),
        ("예약 건수", "bookings", False),
        ("점유율 (%)", "occupancy", True),
    )
    for label, key, is_rate in rows:
        row = first[key]
        if is_rate:
            print(f"{label:<16}{_pct(row['a']):>12}{_pct(row['b']):>12}{_pct(row['delta']):>12}")
        else:
            change = (row['delta'] / row['a'] * 100) if row['a'] else 0.0
            print(f"{label:<16}{row['a']:>12,.1f}{row['b']:>12,.1f}{change:>11.1f}%")
    print()
    print(
        f"ΔV = {delta['mean']:,.1f} ± {delta['sd']:,.1f} "
        f"(95% CI {delta['ci_low']:,.1f} ~ {delta['ci_high']:,.1f}), "
        f"부호 일관성 {delta['sign_share'] * 100:.0f}%"
    )
    print()
    print("결과 2: 아키타입별 전환율")
    print(f"{'아키타입':<12}{'인원':>6}{'정적 (%)':>10}{'동적 (%)':>10}{'변화 (pp)':>12}")
    for value, row in payload["result_2"]["archetype"].items():
        change = (row["conversion_b"] - row["conversion_a"]) * 100
        print(
            f"{row['label']:<12}{row['arrivals']:>6.1f}"
            f"{row['conversion_a'] * 100:>10.1f}{row['conversion_b'] * 100:>10.1f}{change:>+12.1f}"
        )
    print()
    print("규칙성 검증")
    reg = payload["regularities"]
    print(f"  동적에서만 예약 {reg['book_only_dynamic']}, 정적에서만 예약 {reg['book_only_static']}")
    print(f"  양쪽 예약 중 동적 가격이 더 낮은 비율 {reg['cheaper_share'] * 100:.1f}%")
    print(f"  경쟁사 평균가 미만 예약 비율 {reg['bookings_below_competitor_share'] * 100:.1f}%")
    print("  충성도 전환율: " + ", ".join(
        f"{tier} {row['conversion_a'] * 100:.1f}->{row['conversion_b'] * 100:.1f}"
        for tier, row in payload["result_2"]["loyalty"].items()
    ))
    if args.vs_paper:
        from .icws_reference import PAPER_RESULTS

        print()
        print("논문 대조 (ICWS 2026 IV.B.1-IV.B.3)")
        print(f"{'지표':<16}{'논문 정적':>12}{'우리 정적':>12}{'논문 동적':>12}{'우리 동적':>12}")
        paper_rows = (
            ("전환율 (%)", "conversion", True),
            ("매출", "revenue", False),
            ("ADR", "adr", False),
            ("RevPAR", "revpar", False),
            ("객실숙박", "room_nights", False),
        )
        for label, key, is_rate in paper_rows:
            paper_static = PAPER_RESULTS["static"][key]
            paper_dynamic = PAPER_RESULTS["dynamic"][key]
            ours_static = first[key]["a"]
            ours_dynamic = first[key]["b"]
            if is_rate:
                cells = (paper_static * 100, ours_static * 100, paper_dynamic * 100, ours_dynamic * 100)
                print(f"{label:<16}" + "".join(f"{cell:>12.1f}" for cell in cells))
            else:
                cells = (paper_static, ours_static, paper_dynamic, ours_dynamic)
                print(f"{label:<16}" + "".join(f"{cell:>12,.1f}" for cell in cells))
        print()
        print(f"{'아키타입':<12}{'논문 정적':>10}{'우리 정적':>10}{'논문 동적':>10}{'우리 동적':>10}")
        for value, row in payload["result_2"]["archetype"].items():
            print(
                f"{row['label']:<12}"
                f"{PAPER_RESULTS['segment_static'][value] * 100:>10.1f}"
                f"{row['conversion_a'] * 100:>10.1f}"
                f"{PAPER_RESULTS['segment_dynamic'][value] * 100:>10.1f}"
                f"{row['conversion_b'] * 100:>10.1f}"
            )
    print()
    if isinstance(engine, LLMBackend):
        print(f"모델 {engine.client.config.model}, 사용량 {engine.client.usage.summary()}")
        print("증거 등급: 실모델 호출 — 유효응답률과 캐시 적중률을 함께 보고할 것")
    else:
        print("증거 등급: 결정론 백엔드 실행 — LLM 행동 근거 아님")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
