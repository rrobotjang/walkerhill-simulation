from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .graph import FACILITIES, FNB_VENUES

KNOWN_TRAVEL_MINUTES = {("PIZZA_HILL", "LUX_BAR"): 12}
VENUE_ALIASES = {"LUXBAR": "LUX_BAR"}
# Replay supports both F&B venues and general facilities.
DESTINATION_WINDOWS = {
    destination_id: window
    for destination_id, _, _, window in (*FNB_VENUES, *FACILITIES)
}


def _canonical_venue(value: str) -> str | None:
    normalized = value.strip().upper().replace(" ", "_").replace("-", "_")
    if normalized in DESTINATION_WINDOWS:
        return normalized
    return VENUE_ALIASES.get(normalized)


def _canonical_origin(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper().replace(" ", "_").replace("-", "_")
    if normalized.endswith("_ENTRANCE"):
        normalized = normalized.removesuffix("_ENTRANCE")
    return _canonical_venue(normalized)


def _decision_venue(response: dict[str, Any]) -> str | None:
    # Resolve the destination independently from the action type.
    # WINE_FAIR is an action; FOREST_PARK is its destination.
    for key in ("target_outlet", "target", "location", "decision"):
        value = response.get(key)
        if not isinstance(value, str):
            continue
        venue = _canonical_venue(value)
        if venue:
            return venue
        normalized = value.upper().replace(" ", "_")
        for alias, canonical in VENUE_ALIASES.items():
            if alias in normalized:
                return canonical
        if "LUX_BAR" in normalized:
            return "LUX_BAR"
    return None

def _event_action(response: dict[str, Any]) -> str:
    value = response.get("decision", response.get("action", ""))
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _checkin_location(response: dict[str, Any]) -> str | None:
    value = response.get("location")
    if not isinstance(value, str):
        return None

    normalized = value.strip().upper().replace(" ", "_").replace("-", "_")

    if normalized in {"HOTEL_GATE", "HOTEL_ENTRANCE"}:
        return normalized

    return None

def _parse_clock(value: str) -> int:
    hour_text, minute_text = value.split(":", maxsplit=1)
    hour, minute = int(hour_text), int(minute_text)
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError(f"invalid service-window time: {value!r}")
    return hour * 60 + minute


def _inside_service_window(venue_id: str, arrival: datetime) -> bool | None:
    window = DESTINATION_WINDOWS.get(venue_id)
    if window is None or "-" not in window:
        return None
    opens_text, closes_text = window.split("-", maxsplit=1)
    opens, closes = _parse_clock(opens_text), _parse_clock(closes_text)
    minute = arrival.hour * 60 + arrival.minute
    if opens <= closes:
        return opens <= minute < closes
    return minute >= opens or minute < closes


def _parse_raw_response(event: dict[str, Any]) -> dict[str, Any]:
    api_record = event.get("api_call_record")
    if not isinstance(api_record, dict):
        raise ValueError(f"{event.get('event_id', '<unknown>')}: missing api_call_record")
    raw = api_record.get("llm_raw_response")
    if not isinstance(raw, str):
        raise ValueError(f"{event.get('event_id', '<unknown>')}: missing llm_raw_response")
    try:
        response = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{event.get('event_id', '<unknown>')}: llm_raw_response is not valid JSON"
        ) from exc
    if not isinstance(response, dict):
        raise ValueError(f"{event.get('event_id', '<unknown>')}: response must be a JSON object")
    return response

def replay_scenario(document: dict[str, Any]) -> dict[str, Any]:
    metadata = document.get("simulation_metadata")
    events = document.get("replay_event_stream")
    if not isinstance(metadata, dict):
        raise ValueError("simulation_metadata must be an object")
    if not isinstance(events, list) or not events:
        raise ValueError("replay_event_stream must be a non-empty list")

    warnings: list[str] = []
    replayed: list[dict[str, Any]] = []
    mode_timestamps: dict[str, list[datetime]] = {}

    for event in events:
        if not isinstance(event, dict):
            raise ValueError("each replay event must be an object")
        event_id = event.get("event_id")
        timestamp_text = event.get("timestamp")
        mode = event.get("mode")
        if not isinstance(event_id, str) or not isinstance(timestamp_text, str):
            raise ValueError("each event requires string event_id and timestamp")
        if not isinstance(mode, str):
            raise ValueError(f"{event_id}: mode must be a string")
        try:
            timestamp = datetime.fromisoformat(timestamp_text)
        except ValueError as exc:
            # ReAct currently records local time as HH:MM.
            # Use a fixed synthetic date because replay checks time-of-day,
            # travel duration, and ordering, not the actual calendar date.
            try:
                if len(timestamp_text) != 5 or timestamp_text[2] != ":":
                    raise ValueError("expected HH:MM")
                _parse_clock(timestamp_text)
                hour, minute = map(int, timestamp_text.split(":"))
                timestamp = datetime(2000, 1, 1, hour, minute)
            except (ValueError, TypeError):
                raise ValueError(
                    f"{event_id}: invalid timestamp {timestamp_text!r}; "
                    "expected ISO 8601 or HH:MM"
                ) from exc
        mode_timestamps.setdefault(mode, []).append(timestamp)

        response = _parse_raw_response(event)
        target = _decision_venue(response)
        spend = response.get(
            "spend_krw",
            response.get("spend", response.get("amount_krw")),
        )
        # 지출이 기록되지 않은 경우 None으로 유지한다.
        # 실제 0원 지출과 구분해야 한다.
        if spend is None:
            pass
        elif (
            isinstance(spend, bool)
            or not isinstance(spend, int)
            or spend < 0
        ):
            raise ValueError(
                f"{event_id}: spend must be a non-negative integer or None"
            )
        before = event.get("state_snapshot_before")
        after = event.get("state_snapshot_after")
        if not isinstance(before, dict) or not isinstance(after, dict):
            raise ValueError(f"{event_id}: state snapshots must be objects")
        
        checks: dict[str, dict[str, Any]] = {}
        
        # Check-in is a hotel-state transition, not an F&B visit.
        if _event_action(response) in {"checkin", "check_in", "check-in"}:
            checkin_location = _checkin_location(response)
        
            if checkin_location is None:
                raise ValueError(
                    f"{event_id}: checkin response does not identify a supported hotel location"
                )
        
            reported_location = after.get("location")
            location_matches = (
                isinstance(reported_location, str)
                and reported_location.strip().upper().replace(" ", "_").replace("-", "_")
                == checkin_location
            )
        
            checks["destination"] = {
                "status": "passed" if location_matches else "failed",
                "action": "checkin",
                "expected_location": checkin_location,
                "reported_location": reported_location,
            }
        
            replayed.append(
                {
                    "event_id": event_id,
                    "round": event.get("round"),
                    "mode": mode,
                    "timestamp": timestamp_text,
                    "trigger": event.get("trigger"),
                    "action": "checkin",
                    "target_outlet": None,
                    "location": checkin_location,
                    "spend_krw": spend,
                    "checks": checks,
                    "recorded_invariant_claim": event.get("invariant_check_result"),
                }
            )
            continue
        
        # Leave is a hotel-exit state transition, not a venue visit.
        if _event_action(response) in {"leave", "exit", "check_out", "checkout"}:
            origin = _canonical_origin(before.get("location"))
            reported_location = after.get("location")
            response_location = response.get("location")

            normalized_response_location = (
                response_location.strip().upper().replace(" ", "_").replace("-", "_")
                if isinstance(response_location, str)
                else None
            )
            normalized_reported_location = (
                reported_location.strip().upper().replace(" ", "_").replace("-", "_")
                if isinstance(reported_location, str)
                else None
            )

            if origin is None:
                raise ValueError(
                    f"{event_id}: leave event has an unsupported origin"
                )

            location_matches = (
                normalized_response_location == "HOTEL_GATE"
                and normalized_reported_location == "HOTEL_GATE"
            )

            checks["destination"] = {
                "status": "passed" if location_matches else "failed",
                "action": "leave",
                "origin": origin,
                "expected_location": "HOTEL_GATE",
                "reported_location": reported_location,
            }

            replayed.append(
                {
                    "event_id": event_id,
                    "round": event.get("round"),
                    "mode": mode,
                    "timestamp": timestamp_text,
                    "trigger": event.get("trigger"),
                    "action": "leave",
                    "target_outlet": None,
                    "location": "HOTEL_GATE",
                    "spend_krw": spend,
                    "checks": checks,
                    "recorded_invariant_claim": event.get("invariant_check_result"),
                }
            )
            continue

        if target is None:
            raise ValueError(
                f"{event_id}: response does not identify a supported venue"
            )

        
        budget_before = before.get("budget_krw")
        budget_after = after.get("budget_krw")
        
        if (
            spend is None
            or not isinstance(budget_before, int)
            or isinstance(budget_before, bool)
        ):
            reason = (
                "spend amount is missing from source event"
                if spend is None
                else "no before-budget snapshot"
            )
        
            checks["budget"] = {
                "status": "not_checked",
                "reason": reason,
            }
        
        elif spend > budget_before:
            checks["budget"] = {
                "status": "failed",
                "available_krw": budget_before,
                "spend_krw": spend,
            }
        
        else:
            expected_remaining = budget_before - spend
        
            budget_matches = (
                budget_after is None
                or (
                    isinstance(budget_after, int)
                    and not isinstance(budget_after, bool)
                    and budget_after == expected_remaining
                )
            )
        
            checks["budget"] = {
                "status": "passed" if budget_matches else "failed",
                "available_krw": budget_before,
                "spend_krw": spend,
                "expected_remaining_krw": expected_remaining,
                "reported_remaining_krw": budget_after,
            }

            
            #else:
             #   checks["budget"] = {
              #      "status": "not_checked",
               #     "reason": "no before-budget snapshot",
                #}

        reported_location = after.get("location")
        canonical_reported_location = (
            _canonical_venue(reported_location) if isinstance(reported_location, str) else None
        )
        location_matches = canonical_reported_location == target
        checks["destination"] = {
            "status": "passed" if location_matches else "failed",
            "decision_target": target,
            "reported_location": reported_location,
        }

        origin = _canonical_origin(before.get("location"))
        travel_minutes = KNOWN_TRAVEL_MINUTES.get((origin, target))
        if travel_minutes is None:
            checks["travel_time"] = {
                "status": "not_checked",
                "reason": "no route duration configured for this origin and destination",
            }
            arrival = None
        else:
            arrival = timestamp + timedelta(minutes=travel_minutes)
            checks["travel_time"] = {
                "status": "passed",
                "minutes": travel_minutes,
                "arrival_time": arrival.isoformat(),
            }

        window_time = arrival or timestamp
        is_open = _inside_service_window(target, window_time)
        if is_open is None:
            checks["operating_window"] = {
                "status": "not_checked",
                "reason": "no service window configured for the destination",
            }
        elif arrival is None:
            checks["operating_window"] = {
                "status": "not_checked",
                "reason": "arrival time is unknown; departure time is within the window"
                if is_open
                else "arrival time is unknown and departure time is outside the window",
            }
        else:
            checks["operating_window"] = {
                "status": "passed" if is_open else "failed",
                "checked_at": arrival.isoformat(),
                "service_window": DESTINATION_WINDOWS[target],
            }

        replayed.append(
            {
                "event_id": event_id,
                "round": event.get("round"),
                "mode": mode,
                "timestamp": timestamp_text,
                "trigger": event.get("trigger"),
                "action": _event_action(response) or "visit_and_spend",
                "target_outlet": target,
                "location": target,
                "spend_krw": spend,
                "checks": checks,
                "recorded_invariant_claim": event.get("invariant_check_result"),
            }
        )

    for mode, timestamps in mode_timestamps.items():
        if any(current < previous for previous, current in zip(timestamps, timestamps[1:])):
            warnings.append(f"events within mode {mode!r} are not in chronological order")
    modes = {event.get("mode") for event in events if isinstance(event, dict)}
    if len(modes) > 1:
        warnings.append(
            "events from multiple modes are reported independently; their timestamps are not "
            "treated as one continuous replay"
        )

    failed_checks = [
        f"{event['event_id']}.{name}"
        for event in replayed
        for name, result in event["checks"].items()
        if result["status"] == "failed"
    ]
    unchecked = [
        f"{event['event_id']}.{name}"
        for event in replayed
        for name, result in event["checks"].items()
        if result["status"] == "not_checked"
    ]
    if failed_checks:
        status = "failed"
    elif unchecked:
        status = "passed_with_unverified_checks"
    else:
        status = "passed"

    return {
        "project": metadata.get("project"),
        "version": metadata.get("version"),
        "declared_max_rounds": metadata.get("max_rounds"),
        "events_in_stream": len(replayed),
        "status": status,
        "events": replayed,
        "failed_checks": failed_checks,
        "unverified_checks": unchecked,
        "warnings": warnings,
        "invariant_note": (
            "The JSON's aggregate six-invariant claim is recorded but cannot be independently "
            "verified because the individual invariant definitions are not provided."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Replay recorded Walkerhill scenario events."
    )
    parser.add_argument("scenario_json", type=Path)
    args = parser.parse_args(argv)

    try:
        document = json.loads(
            args.scenario_json.read_text(encoding="utf-8")
        )

        if not isinstance(document, dict):
            raise ValueError("scenario JSON root must be an object")

        # 여기부터 디버그 코드
        print("=== REPLAY INPUT DIAGNOSTIC ===")
        print("Root type:", type(document).__name__)

        metadata = document.get("simulation_metadata")
        print("Metadata type:", type(metadata).__name__)
        print("Metadata value:", repr(metadata))
        print("Event stream type:",
              type(document.get("replay_event_stream")).__name__)

        # 실제 Replay 실행
        result = replay_scenario(document)

    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"scenario replay failed: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
