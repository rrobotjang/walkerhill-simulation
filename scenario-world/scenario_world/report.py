from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Literal

from .config import Settings
from .llm import LLMClient
from .models import ScenarioRequest
from .products import PRODUCT_BY_ID

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ReportResult:
    markdown: str
    source: Literal["llm", "fallback"]
    model: str | None = None


def _number(value: Any) -> int | float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def extract_facts(
    request: ScenarioRequest, persona_ids: list[str], response: dict[str, Any]
) -> dict[str, Any]:
    plans = response.get("plans") if isinstance(response.get("plans"), dict) else {}
    visits = response.get("visits") if isinstance(response.get("visits"), dict) else {}
    persona_rows = []
    for pid in persona_ids:
        plan = plans.get(pid) if isinstance(plans.get(pid), dict) else {}
        summary = plan.get("summary") if isinstance(plan.get("summary"), dict) else {}
        visit = visits.get(pid) if isinstance(visits.get(pid), dict) else {}
        persona_rows.append(
            {
                "persona_id": pid,
                "building": visit.get("building"),
                "party_size": visit.get("party_size"),
                "completed": summary.get("completed"),
                "actions": _number(summary.get("n_actions")),
                "room_price_krw": _number(summary.get("room_price_krw")),
                "additional_spend_krw": _number(summary.get("additional_spend_krw")),
                "spent_krw": _number(summary.get("spent_krw")),
                "spend_basis": summary.get("spend_basis"),
                "scenes": len(plan.get("scenes") or []),
            }
        )

    operating = response.get("operating_summary")
    if not isinstance(operating, dict):
        operating = {}
    return {
        "scenario_name": request.name,
        "prompt": request.prompt,
        "product_id": request.package_id,
        "product_label": PRODUCT_BY_ID[request.package_id].label,
        "start_date": request.start_date.isoformat(),
        "duration": request.duration,
        "persona_ids": persona_ids,
        "visit_id": response.get("visit_id"),
        "engine": response.get("engine"),
        "judgment": response.get("judgment"),
        "visit": response.get("visit"),
        "personas": persona_rows,
        "operating_summary": operating,
        "notices": response.get("notices") or [],
        "input_missing": response.get("input_missing") or [],
        "shared_world": response.get("shared_world"),
        "sales_forecast": response.get("sales_forecast"),
    }


def render_fallback_report(facts: dict[str, Any]) -> str:
    rows = "\n".join(
        (
            "| {persona_id} | {building} | {party_size} | {actions} | "
            "{room_price_krw} | {additional_spend_krw} | {spent_krw} | {completed} |"
        ).format(**row)
        for row in facts["personas"]
    )
    notices = ", ".join(str(x) for x in facts["notices"]) or "없음"
    missing = ", ".join(str(x) for x in facts["input_missing"]) or "없음"
    judgment = facts.get("judgment") or {}
    return f"""# {facts['scenario_name']}

## 시나리오
- 상품: {facts['product_label']} (`{facts['product_id']}`)
- 방문일: {facts['start_date']} · {facts['duration']}
- 페르소나: {', '.join(facts['persona_ids'])}
- 입력 프롬프트: {facts['prompt']}

## 실행 결과
- HILLINK visit_id: `{facts.get('visit_id')}`
- 판단 모드: {judgment.get('actual', 'rules')} ({judgment.get('policy', 'RULE_ONLY')})
- 공유 월드: {facts.get('shared_world') or 'independent'}

| 페르소나 | 건물 | 인원 | 행동 수 | 객실 기준가(원) | 부대 지출(원) | 총액(원) | 완료 |
|---|---|---:|---:|---:|---:|---:|---|
{rows}

## 관찰 신호
- notices: {notices}
- input_missing: {missing}
- 운영 요약: `{json.dumps(facts['operating_summary'], ensure_ascii=False)}`
- 총 지출은 객실 패키지 기준가 1회와 시뮬레이션 부대 지출을 합산한다.

## 해석
이 결과는 가상 시나리오의 **관찰된 시뮬레이션 차이**이며, 실제 예약·매출·인과 효과가 아니다.
페르소나의 행동 성향은 유지하되 건물·인원·패키지·방문 목적은 운영자가 선언한 가상 조건이다.
객실 패키지 가격은 공식 시작가 참고값이며 확정 판매가가 아니다.

## 한계
- HILLINK LIVE LLM은 기본적으로 비활성화되어 있으며, 이 실행은 rules/replay 경계 안에서 해석해야 한다.
- 산타빌리지 세션·패키지 재고·예약 사실은 확인되지 않았다.
- 표의 지출은 시뮬레이션 원장 기준이며 실제 결제가 아니다.
"""


def compact_report_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """Drop bulky trace payloads before sending report facts to a model."""
    operating = facts.get("operating_summary")
    compact_operating: dict[str, Any] = {}
    if isinstance(operating, dict):
        for key in (
            "schema",
            "teams",
            "persons",
            "team_mornings",
            "breakfast",
            "services",
            "dinner",
            "simulated",
            "rejected_reference_entries",
            "sample_notes",
            "basis",
        ):
            if key in operating:
                compact_operating[key] = operating[key]
    return {
        "scenario_name": facts.get("scenario_name"),
        "prompt": facts.get("prompt"),
        "product_id": facts.get("product_id"),
        "product_label": facts.get("product_label"),
        "start_date": facts.get("start_date"),
        "duration": facts.get("duration"),
        "persona_ids": facts.get("persona_ids"),
        "visit_id": facts.get("visit_id"),
        "engine": facts.get("engine"),
        "judgment": facts.get("judgment"),
        "personas": facts.get("personas", []),
        "operating_summary": compact_operating,
        "notices": facts.get("notices", []),
        "input_missing": facts.get("input_missing", []),
        "shared_world": facts.get("shared_world"),
        "sales_forecast": _compact_sales_forecast(facts.get("sales_forecast")),
    }


def _compact_sales_forecast(forecast: Any) -> dict[str, Any] | None:
    if not isinstance(forecast, dict):
        return None
    return {
        "method": forecast.get("method"),
        "status": forecast.get("status"),
        "model": forecast.get("model"),
        "covered_visit_count": forecast.get("covered_visit_count"),
        "sku_totals": [
            {
                "venue_id": row.get("venue_id"),
                "item_label": row.get("item_label"),
                "estimated_quantity": row.get("estimated_quantity"),
                "billing_unit": row.get("billing_unit"),
            }
            for row in forecast.get("sku_totals", [])
            if isinstance(row, dict)
        ],
        "uncovered_visits": [
            {
                "persona_id": row.get("persona_id"),
                "venue_id": row.get("venue_id"),
                "time": row.get("time"),
                "reason": row.get("reason"),
            }
            for row in forecast.get("uncovered_visits", [])
            if isinstance(row, dict)
        ],
        "limitations": forecast.get("limitations", []),
    }


def clean_markdown(text: str) -> str:
    """Remove model preambles and code fences while preserving the report body."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:markdown|md)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    heading = re.search(r"(?m)^#{1,3}\s+\S", cleaned)
    if heading and heading.start() > 0:
        cleaned = cleaned[heading.start() :].strip()
    return cleaned


async def _llm_report(
    facts: dict[str, Any],
    settings: Settings,
    llm: LLMClient | None,
) -> ReportResult:
    client = llm or LLMClient(settings)
    compact = compact_report_facts(facts)
    result = await client.chat(
        system=(
            "You write concise operator-facing simulation reports in Korean. "
            "Return only the final Markdown report. Do not output analysis, planning, "
            "chain-of-thought, or a preamble. Start directly with a Markdown heading. "
            "Use only the supplied JSON facts. Never invent bookings, confirmed prices, "
            "sales forecasts, or causal effects. Separate observed simulation output from "
            "interpretation, and state the rules/replay boundary explicitly. The persona "
            "spent_krw value includes the room package reference price plus additional "
            "simulated spend; do not add the room price a second time. If supplied, "
            "sales_forecast contains uncalibrated persona-based menu-unit estimates; "
            "report them only as estimates and never as observed sales. Do not add a "
            "separate menu-volume table; a validated section is appended from the facts."
        ),
        user=(
            "Write a Markdown report with these sections: 시나리오, 실행 결과, 관찰 신호, "
            "해석, 한계, 다음 검증. Include a persona-level table when facts.personas exists. "
            "Keep it under 900 words. Return only the report body.\n\nFACTS:\n"
            + json.dumps(compact, ensure_ascii=False, indent=2)
        ),
        temperature=0.1,
        max_tokens=min(settings.llm_max_context, 10000),
    )
    return ReportResult(
        markdown=clean_markdown(result.text), source="llm", model=result.model
    )


def _sales_forecast_section(forecast: Any) -> str:
    if not isinstance(forecast, dict):
        return ""
    status = forecast.get("status")
    title = "## 메뉴 소비량 추정 (시뮬레이션)"
    if status != "estimated":
        message = {
            "no_supported_visits": (
                "방문 장소 중 공식 메뉴 항목이 연결된 업장이 없어 "
                "SKU 단위 추정을 생성하지 않았습니다."
            ),
            "llm_disabled": "LLM이 비활성화되어 페르소나 기반 메뉴량 추정을 생성하지 않았습니다.",
            "failed": f"추정 실패: {forecast.get('error') or '원인 미상'}",
        }.get(status, f"추정 상태: {status or 'unknown'}")
        uncovered = forecast.get("uncovered_visits") or []
        venues = ", ".join(
            f"{row.get('venue_id')} {row.get('time') or ''}".strip()
            for row in uncovered
            if isinstance(row, dict)
        )
        suffix = f"\n- 메뉴 미지원 방문: {venues}" if venues else ""
        return (
            f"{title}\n- {message}{suffix}\n"
            "- 실제 POS 매출이 아니며, 메뉴 기준 판매량 추정치입니다."
        )

    totals = forecast.get("sku_totals") or []
    rows = "\n".join(
        "| {venue_label} | {item_label} | {estimated_quantity} | {billing_unit} |".format(**row)
        for row in totals
        if isinstance(row, dict)
    )
    if not rows:
        rows = "| 메뉴 주문 없음 | — | 0 | — |"
    uncovered = forecast.get("uncovered_visits") or []
    uncovered_text = ", ".join(
        f"{row.get('venue_id')} {row.get('time') or ''}".strip()
        for row in uncovered
        if isinstance(row, dict)
    ) or "없음"
    return (
        f"{title}\n"
        f"- 방법: 페르소나 기반 메뉴 선택 · 모델: {forecast.get('model') or '—'}\n"
        "- 단위는 각 메뉴의 원문 판매 단위이며, 방문한 업장에 연결된 SKU만 집계합니다.\n"
        "- POS 실적 또는 보정된 매출 예측이 아니며, 금액은 산출하지 않았습니다.\n\n"
        "| 업장 | 메뉴 | 추정 수량 | 판매 단위 |\n"
        "|---|---|---:|---|\n"
        f"{rows}\n\n"
        f"- 메뉴 미지원 방문: {uncovered_text}"
    )


def _append_sales_forecast(markdown: str, forecast: Any) -> str:
    section = _sales_forecast_section(forecast)
    if not section:
        return markdown
    return f"{markdown.rstrip()}\n\n{section}\n"


async def generate_report(
    request: ScenarioRequest,
    persona_ids: list[str],
    response: dict[str, Any],
    settings: Settings,
    llm: LLMClient | None = None,
) -> ReportResult:
    facts = extract_facts(request, persona_ids, response)
    if settings.llm_enabled:
        try:
            result = await _llm_report(facts, settings, llm)
            return ReportResult(
                markdown=_append_sales_forecast(result.markdown, facts.get("sales_forecast")),
                source=result.source,
                model=result.model,
            )
        except Exception as exc:
            logger.warning("report LLM failed; using deterministic fallback: %s", exc)
    return ReportResult(
        markdown=_append_sales_forecast(
            render_fallback_report(facts), facts.get("sales_forecast")
        ),
        source="fallback",
    )
