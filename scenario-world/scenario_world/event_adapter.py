from __future__ import annotations

from typing import Any, Literal

from scenario_world.models import AmountProvenance, CanonicalEvent

Branch = Literal["current", "baseline", "standalone"]


def _normalize_amount(action: dict[str, Any]) -> AmountProvenance:
    charge = action.get("charge")
    source = action.get("source")

    if isinstance(charge, dict):
        value = charge.get("krw")
        raw_status = str(charge.get("status") or "").strip().lower()
        amount_source = str(
            charge.get("source") or raw_status or source or "autonomy_log"
        )
    else:
        value = charge
        raw_status = str(action.get("charge_status") or "").strip().lower()
        amount_source = str(source or "autonomy_log")

    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return AmountProvenance(
            value_krw=None,
            status="unknown",
            source=amount_source,
        )

    zero_labels = {
        "zero", "free", "included", "complimentary", "confirmed zero"
    }

    if value == 0:
        if raw_status in zero_labels:
            return AmountProvenance(
                value_krw=0,
                status="zero",
                source=amount_source,
            )
        return AmountProvenance(
            value_krw=None,
            status="unknown",
            source=amount_source,
        )

    if raw_status in {"actual", "confirmed", "pos"}:
        status = "actual"
    elif raw_status in {
        "estimated", "estimate", "llm estimate", "llm_estimate"
    }:
        status = "estimated"
    else:
        status = "reported"

    return AmountProvenance(
        value_krw=value,
        status=status,
        source=amount_source,
    )


def autonomy_branch_to_events(
    response: dict[str, Any],
    persona_ids: list[str],
    branch: Branch = "current",
) -> tuple[list[CanonicalEvent], list[dict[str, Any]]]:

    rows = response.get(
        "personas" if branch == "current" else branch
    )

    if not isinstance(rows, dict):
        return [], [{
            "branch": branch,
            "reason": "branch_data_missing_or_invalid",
        }]

    events: list[CanonicalEvent] = []
    issues: list[dict[str, Any]] = []

    for persona_id in persona_ids:
        persona_row = rows.get(persona_id)

        if not isinstance(persona_row, dict):
            issues.append({
                "persona_id": persona_id,
                "branch": branch,
                "reason": "persona_data_missing_or_invalid",
            })
            continue

        logs = persona_row.get("log")

        if not isinstance(logs, list):
            issues.append({
                "persona_id": persona_id,
                "branch": branch,
                "reason": "log_missing_or_invalid",
            })
            continue

        for index, action in enumerate(logs):
            if not isinstance(action, dict):
                issues.append({
                    "persona_id": persona_id,
                    "branch": branch,
                    "raw_index": index,
                    "reason": "log_entry_not_object",
                })
                continue

            start_time = (
                action.get("t")
                or action.get("start_time")
                or action.get("time")
            )
            end_time = action.get("e") or action.get("end_time")
            action_name = (
                action.get("act")
                or action.get("action")
                or action.get("label")
            )
            venue_id = (
                action.get("loc")
                or action.get("venue_id")
                or action.get("location")
            )

            try:
                event = CanonicalEvent(
                    event_id=f"{persona_id}:{branch}:{index:04d}",
                    persona_id=persona_id,
                    branch=branch,
                    start_time=str(start_time) if start_time else None,
                    end_time=str(end_time) if end_time else None,
                    action=str(action_name) if action_name else None,
                    venue_id=str(venue_id) if venue_id else None,
                    domain=(
                        str(action["domain"])
                        if action.get("domain") is not None else None
                    ),
                    amount=_normalize_amount(action),
                    source=(
                        str(action["source"])
                        if action.get("source") is not None else None
                    ),
                    raw_index=index,
                    metadata={
                        "label": action.get("label"),
                    },
                    )
            except Exception as exc:
                issues.append({
                    "persona_id": persona_id,
                    "branch": branch,
                    "raw_index": index,
                    "reason": "event_validation_failed",
                    "detail": str(exc),
                })
                continue

            events.append(event)

    return events, issues
