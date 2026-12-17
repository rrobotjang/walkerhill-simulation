from __future__ import annotations

from typing import Any

from .models import AutonomyRequest, ScenarioRequest
from .products import get_runnable_product


def build_autonomy_payload(
    request: AutonomyRequest, persona_ids: list[str]
) -> dict[str, Any]:
    return {
        "personas": persona_ids,
        "mode": request.mode,
        "intervention": request.intervention,
        "compare": request.compare,
        "seed": request.seed,
    }


def build_visit_payload(request: ScenarioRequest, persona_ids: list[str]) -> dict[str, Any]:
    product = get_runnable_product(request.package_id)
    if product.building != request.building:
        raise ValueError(
            f"package {product.id} requires building={product.building}, got {request.building}"
        )
    if not persona_ids:
        raise ValueError("at least one persona is required")

    scenario = None
    if request.event_enabled:
        scenario = {
            "event_card_id": "SANTA_KIDS_VILLAGE_2026",
            "enabled": True,
            "entitlements": {
                pid: {
                    "selected_package": True,
                    "package_id": product.id,
                    "included_people": request.party_size,
                }
                for pid in persona_ids
            },
            "assumptions": {
                "booked_sessions": {
                    pid: {"date": request.start_date.isoformat(), "start": "15:20"}
                    for pid in persona_ids
                },
                "santa_before_checkin": "operator_virtual_allowed",
            },
        }
    children = []
    if request.child_age_months > 0:
        children.append(
            {
                "age_months": request.child_age_months,
                "school_stage": "preschool"
                if request.child_age_months < 72
                else "elementary",
            }
        )
    conditions = {
        pid: {
            "building": product.building,
            "party_size": request.party_size,
            "party_composition": {
                "adult_count": request.adult_count,
                "children": children,
            },
            "visit_purpose": request.visit_purpose,
        }
        for pid in persona_ids
    }
    return {
        "personas": persona_ids,
        "duration": request.duration,
        "start_date": request.start_date.isoformat(),
        "event_mode": "none",
        "behavior_engine": "m4_c01",
        "simulation_mode": "independent",
        "judgment_mode": request.judgment_mode,
        "scenario": scenario,
        "visit_conditions": conditions,
        "seed": request.seed,
        "include_ledger": request.include_ledger,
    }
