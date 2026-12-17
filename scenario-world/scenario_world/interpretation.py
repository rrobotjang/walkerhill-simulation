from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .config import Settings
from .llm import LLMClient
from .models import (
    Interpretation,
    InterpretationRequest,
    PersonaReading,
    SimulationRecord,
)
from .personas import PersonaCatalog
from .report import extract_facts

logger = logging.getLogger(__name__)

ONTOLOGY_LABELS_EN = {
    "가족·친족": "family / relatives",
    "커플·기념일": "couple / anniversary",
    "혼자 휴식": "solo rest",
    "친구·모임": "friends / gathering",
    "비즈니스·접대": "business / hosting",
    "미식 방문": "culinary visit",
    "휴식·산책 동행": "wellness / walk companion",
    "골프·스포츠 모임": "golf / sports group",
    "공항 이동·여행": "airport transit / travel",
    "미분류": "unclassified",
}


class _PersonaReadingDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    persona_id: str
    interpretation: str = Field(min_length=1)


class _InterpretationDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str = Field(min_length=1)
    persona_readings: list[_PersonaReadingDraft] = Field(default_factory=list)
    signals: list[str] = Field(default_factory=list)
    next_validation: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


def translate_ontology(ontology_type: str) -> str:
    return ONTOLOGY_LABELS_EN.get(ontology_type, ontology_type)


def build_interpretation_facts(
    record: SimulationRecord,
    catalog: PersonaCatalog,
    request: InterpretationRequest,
) -> dict[str, Any]:
    if record.hillink_response is None:
        raise ValueError("interpretation requires a completed simulation")
    facts = extract_facts(record.request, record.request.persona_ids, record.hillink_response)
    mapping: dict[str, str] = {}
    for row in facts["personas"]:
        persona = catalog.by_id.get(row["persona_id"])
        ontology_type = persona.ontology_type if persona else "미분류"
        label = translate_ontology(ontology_type) if request.translate_ontology else ontology_type
        row["ontology_type"] = ontology_type
        row["ontology_label"] = label
        mapping[ontology_type] = label
    facts["ontology_map"] = mapping
    facts["language"] = request.language
    return facts


def _compact_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """Keep the interpretation prompt focused on persona/ontology signals."""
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
        "ontology_map": facts.get("ontology_map", {}),
        "notices": (facts.get("notices") or [])[:10],
        "input_missing": (facts.get("input_missing") or [])[:20],
        "shared_world": facts.get("shared_world"),
        "language": facts.get("language"),
    }


def _parse_json_text(text: str) -> dict[str, Any]:
    raw = text.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:].lstrip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("LLM response did not contain a JSON object")
    payload = json.loads(raw[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("LLM response JSON must be an object")
    return payload


def _persona_fallback(row: dict[str, Any], language: str) -> str:
    pid = row["persona_id"]
    label = row.get("ontology_label") or row.get("ontology_type") or "미분류"
    actions = row.get("actions")
    spent = row.get("spent_krw")
    completed = row.get("completed")
    if row.get("spend_basis"):
        room_price = row.get("room_price_krw") or 0
        additional_spend = row.get("additional_spend_krw") or 0
        if language == "en":
            spend_detail = (
                f"{spent:,} KRW total, including {room_price:,} KRW room-package "
                f"reference price and {additional_spend:,} KRW additional spend"
            )
        else:
            spend_detail = (
                f"총 {spent:,}원(객실 패키지 기준가 {room_price:,}원 + "
                f"부대 지출 {additional_spend:,}원)"
            )
    elif language == "en":
        spend_detail = f"{spent:,} KRW spend"
    else:
        spend_detail = f"지출 {spent:,}원"
    if language == "en":
        return (
            f"{pid} is read through the {label} ontology: {actions} simulated actions, "
            f"{spend_detail}, completed={completed}."
        )
    return (
        f"{pid}는 {label} 유형으로 해석된다. 시뮬레이션 행동 {actions}개, "
        f"{spend_detail}, 완료={completed}."
    )


def _fallback(
    record: SimulationRecord,
    facts: dict[str, Any],
    request: InterpretationRequest,
) -> Interpretation:
    rows = facts["personas"]
    total_spend = sum(row.get("spent_krw") or 0 for row in rows)
    room_price_total = sum(row.get("room_price_krw") or 0 for row in rows)
    additional_spend_total = sum(row.get("additional_spend_krw") or 0 for row in rows)
    has_spend_breakdown = any(row.get("spend_basis") for row in rows)
    total_actions = sum(row.get("actions") or 0 for row in rows)
    completed = sum(1 for row in rows if row.get("completed"))
    top = max(rows, key=lambda row: row.get("spent_krw") or 0) if rows else None
    labels = ", ".join(dict.fromkeys(row.get("ontology_label", "") for row in rows))
    english_spend_breakdown = (
        f"The total includes {room_price_total:,} KRW in room-package reference prices "
        f"and {additional_spend_total:,} KRW in additional simulated spend. "
        if has_spend_breakdown
        else ""
    )
    korean_spend_breakdown = (
        f"총액에는 객실 패키지 기준가 {room_price_total:,}원과 "
        f"부대 시뮬레이션 지출 {additional_spend_total:,}원이 포함된다. "
        if has_spend_breakdown
        else ""
    )

    if request.language == "en":
        summary = (
            f"This is a rules-mode simulation observation for {facts['product_label']}, "
            f"covering {len(rows)} approved personas. It produced {total_actions} actions "
            f"and {total_spend:,} KRW of simulated spend across {completed} completed personas. "
            f"{english_spend_breakdown}Ontology labels used: {labels or 'unclassified'}."
        )
        signals = [
            f"Total simulated spend: {total_spend:,} KRW",
            *(
                [
                    f"Room-package reference prices: {room_price_total:,} KRW",
                    f"Additional simulated spend: {additional_spend_total:,} KRW",
                ]
                if has_spend_breakdown
                else []
            ),
            f"Completed personas: {completed}/{len(rows)}",
            f"Highest simulated spend: {top['persona_id']} ({top.get('spent_krw') or 0:,} KRW)"
            if top
            else "No persona rows were available.",
            f"Ontology translation: {'enabled' if request.translate_ontology else 'disabled'}",
        ]
        next_validation = [
            "Compare the observed persona signals with real booking/payment data.",
            "Confirm Santa Village session inventory and the operating calendar.",
            "Repeat the run with a wider approved-persona sample.",
        ]
        caveats = [
            "This is a virtual-condition simulation, not a booking or revenue forecast.",
            "Persona tendencies are kept, but building, party size, package, and purpose are operator-declared.",
            "Prices are official starting-rate references, not confirmed selling prices.",
            *(
                [
                    (
                        "Total simulated spend includes one room-package reference price "
                        "per persona and additional simulated spend."
                    )
                ]
                if has_spend_breakdown
                else []
            ),
            "HILLINK LIVE LLM remains disabled; interpret this within the rules/replay boundary.",
        ]
    else:
        summary = (
            f"{facts['product_label']}에 대한 rules 모드 시뮬레이션 관찰이다. "
            f"승인 페르소나 {len(rows)}명이 행동 {total_actions}개, "
            f"시뮬레이션 지출 {total_spend:,}원을 만들었고 "
            f"{completed}명이 완료됐다. "
            f"{korean_spend_breakdown}사용된 온톨로지 라벨은 {labels or '미분류'}이다."
        )
        signals = [
            f"총 시뮬레이션 지출: {total_spend:,}원",
            *(
                [
                    f"객실 패키지 기준가 합계: {room_price_total:,}원",
                    f"부대 시뮬레이션 지출: {additional_spend_total:,}원",
                ]
                if has_spend_breakdown
                else []
            ),
            f"완료 페르소나: {completed}/{len(rows)}",
            f"최고 지출: {top['persona_id']} ({top.get('spent_krw') or 0:,}원)"
            if top
            else "페르소나 행이 없다.",
            f"온톨로지 번역: {'사용' if request.translate_ontology else '미사용'}",
        ]
        next_validation = [
            "관찰된 페르소나 신호를 실제 예약·결제 데이터와 대조한다.",
            "산타빌리지 세션 재고와 운영 캘린더를 확인한다.",
            "승인 페르소나 표본을 넓혀 반복 실행한다.",
        ]
        caveats = [
            "이 결과는 가상 조건의 시뮬레이션이며 실제 예약·매출·인과 효과가 아니다.",
            "페르소나 성향은 유지하되 건물·인원·패키지·방문 목적은 운영자가 선언한 가상 조건이다.",
            "가격은 공식 시작가 참고값이며 확정 판매가가 아니다.",
            *(
                [
                    (
                        "총 시뮬레이션 지출에는 페르소나별 객실 패키지 기준가 1회와 "
                        "부대 지출이 포함된다."
                    )
                ]
                if has_spend_breakdown
                else []
            ),
            "HILLINK LIVE LLM은 비활성화되어 있으므로 rules/replay 경계 안에서 해석해야 한다.",
        ]

    readings = [
        PersonaReading(
            persona_id=row["persona_id"],
            ontology_type=row.get("ontology_type", "미분류"),
            ontology_label=row.get("ontology_label", "미분류"),
            interpretation=_persona_fallback(row, request.language),
        )
        for row in rows
    ]
    return Interpretation(
        simulation_id=record.id,
        generated_at=datetime.now(timezone.utc),
        source="fallback",
        language=request.language,
        ontology_translation=request.translate_ontology,
        summary=summary,
        persona_readings=readings,
        signals=signals,
        next_validation=next_validation,
        caveats=caveats,
    )


def _merge_readings(
    draft: _InterpretationDraft,
    facts: dict[str, Any],
    language: str,
) -> list[PersonaReading]:
    by_id = {
        row.persona_id: row.interpretation.strip()
        for row in draft.persona_readings
        if row.interpretation.strip()
    }
    readings: list[PersonaReading] = []
    for row in facts["personas"]:
        pid = row["persona_id"]
        readings.append(
            PersonaReading(
                persona_id=pid,
                ontology_type=row.get("ontology_type", "미분류"),
                ontology_label=row.get("ontology_label", "미분류"),
                interpretation=by_id.get(pid) or _persona_fallback(row, language),
            )
        )
    return readings


def _llm_prompt(facts: dict[str, Any], request: InterpretationRequest) -> tuple[str, str]:
    system = (
        "You are the interpretation layer for a synthetic hotel-package simulation. "
        "Return only one JSON object. Do not output analysis, planning, chain-of-thought, "
        "or a preamble. Use only supplied facts. Never invent bookings, confirmed prices, "
        "sales forecasts, or causal effects. Distinguish observed simulation output from "
        "interpretation and keep the rules/replay boundary visible. The total spent_krw "
        "includes the room-package reference price once per persona plus additional "
        "simulated spend."
    )
    compact = _compact_facts(facts)
    user = (
        f"Output language: {request.language}. "
        f"Ontology translation: {'enabled' if request.translate_ontology else 'disabled'}.\n"
        "Read each persona through its ontology_type / ontology_label. "
        "Return JSON with exactly these keys: summary (string), persona_readings "
        "(array of {persona_id, interpretation}), signals (string array), "
        "next_validation (string array), caveats (string array).\n\n"
        "FACTS:\n"
        + json.dumps(compact, ensure_ascii=False, indent=2)
    )
    return system, user


async def generate_interpretation(
    record: SimulationRecord,
    catalog: PersonaCatalog,
    request: InterpretationRequest,
    settings: Settings,
    llm: LLMClient | None = None,
) -> Interpretation:
    facts = build_interpretation_facts(record, catalog, request)
    if settings.llm_enabled:
        client = llm or LLMClient(settings)
        system, user = _llm_prompt(facts, request)
        failures: list[str] = []
        for model in settings.llm_json_models:
            try:
                result = await client.chat_one(
                    model=model,
                    system=system,
                    user=user,
                    temperature=0.1,
                    max_tokens=min(settings.llm_max_context, 10000),
                    json_mode=True,
                )
                draft = _InterpretationDraft.model_validate(_parse_json_text(result.text))
                return Interpretation(
                    simulation_id=record.id,
                    generated_at=datetime.now(timezone.utc),
                    source="llm",
                    model=result.model,
                    language=request.language,
                    ontology_translation=request.translate_ontology,
                    summary=draft.summary.strip(),
                    persona_readings=_merge_readings(draft, facts, request.language),
                    signals=draft.signals,
                    next_validation=draft.next_validation,
                    caveats=draft.caveats,
                )
            except Exception as exc:
                failures.append(f"{model}: {type(exc).__name__}: {exc}")
                logger.warning("interpretation model %s failed: %s", model, exc)
        logger.warning(
            "interpretation LLM failed; using deterministic fallback: %s",
            " | ".join(failures),
        )
    return _fallback(record, facts, request)
