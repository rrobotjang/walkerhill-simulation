from __future__ import annotations

import json

from scenario_world.replay import replay_scenario


def _event(
    *,
    event_id: str = "EVT_WINT_REJECT_01",
    mode: str = "MODE_WINTER_PEAK_WEEK",
    timestamp: str = "2026-12-19T19:00:00+0900",
    origin: str = "PIZZA_HILL_ENTRANCE",
    budget_before: int | None = 150_000,
    budget_after: int | None = 75_000,
    decision: str = "TRANSIT_TO_LUX_BAR",
    spend: int = 75_000,
    after_location: str = "LUX_BAR",
) -> dict:
    before = {"location": origin, "state": "WAITING"}
    after = {"location": after_location, "state": "MOVEANDSPEND"}
    if budget_before is not None:
        before["budget_krw"] = budget_before
    if budget_after is not None:
        after["budget_krw"] = budget_after
    return {
        "event_id": event_id,
        "round": 4,
        "timestamp": timestamp,
        "mode": mode,
        "trigger": "Pizza_Hill_Rejection",
        "state_snapshot_before": before,
        "state_snapshot_after": after,
        "api_call_record": {
            "llm_raw_response": json.dumps({"decision": decision, "spend": spend})
        },
        "invariant_check_result": "PASSED",
    }


def _scenario(*events: dict) -> dict:
    return {
        "simulation_metadata": {
            "project": "test_replay",
            "version": "test",
            "max_rounds": 168,
        },
        "replay_event_stream": list(events),
    }


def test_replay_maps_recorded_decision_and_checks_transit_budget_and_window():
    result = replay_scenario(_scenario(_event()))

    event = result["events"][0]
    assert result["status"] == "passed"
    assert event["target_outlet"] == "LUX_BAR"
    assert event["checks"]["budget"]["expected_remaining_krw"] == 75_000
    assert event["checks"]["travel_time"]["arrival_time"] == "2026-12-19T19:12:00+09:00"
    assert event["checks"]["operating_window"]["status"] == "passed"


def test_replay_flags_known_budget_overrun_and_normalizes_luxbar_alias():
    event = _event(
        event_id="EVT_SUM_CASINO_CALIB_01",
        mode="MODE_SUMMER_PEAK_WEEK",
        timestamp="2026-07-19T20:30:00+0900",
        origin="CASINO_EXIT",
        budget_before=150_000,
        budget_after=0,
        decision="MOVEANDSPEND_TO_LUXBAR",
        spend=180_000,
        after_location="LUXBAR",
    )
    result = replay_scenario(_scenario(event))

    assert result["status"] == "failed"
    assert result["failed_checks"] == ["EVT_SUM_CASINO_CALIB_01.budget"]
    assert result["events"][0]["target_outlet"] == "LUX_BAR"
    assert result["events"][0]["checks"]["travel_time"]["status"] == "not_checked"


def test_replay_does_not_invent_missing_budget_or_route_data():
    event = _event(
        event_id="EVT_SUM_CASINO_CALIB_01",
        mode="MODE_SUMMER_PEAK_WEEK",
        timestamp="2026-07-19T20:30:00+0900",
        origin="CASINO_EXIT",
        budget_before=None,
        budget_after=None,
        decision="MOVEANDSPEND_TO_LUXBAR",
        spend=180_000,
        after_location="LUXBAR",
    )
    result = replay_scenario(_scenario(event))

    assert result["status"] == "passed_with_unverified_checks"
    checks = result["events"][0]["checks"]
    assert checks["budget"]["status"] == "not_checked"
    assert checks["travel_time"]["status"] == "not_checked"
    assert checks["operating_window"]["status"] == "not_checked"


def test_replay_reports_modes_as_independent_scenarios():
    winter = _event()
    summer = _event(
        event_id="EVT_SUM_CASINO_CALIB_01",
        mode="MODE_SUMMER_PEAK_WEEK",
        timestamp="2026-07-19T20:30:00+0900",
        origin="CASINO_EXIT",
        budget_before=None,
        budget_after=None,
        decision="MOVEANDSPEND_TO_LUXBAR",
        spend=180_000,
        after_location="LUXBAR",
    )

    result = replay_scenario(_scenario(winter, summer))

    assert any("multiple modes" in warning for warning in result["warnings"])


def test_replay_supports_general_facility_destination():
    event = {
        "event_id": "EVT_WINE_FAIR_001",
        "round": 1,
        "timestamp": "2026-12-18T17:30:00+09:00",
        "mode": "many",
        "trigger": "choice",
        "state_snapshot_before": {
            "location": "HOTEL_GATE",
        },
        "state_snapshot_after": {
            "location": "FOREST_PARK",
        },
        "api_call_record": {
            "llm_raw_response": json.dumps({
                "decision": "WINE_FAIR",
                "location": "FOREST_PARK",
                "spend": 0,
            })
        },
    }

    result = replay_scenario(_scenario(event))
    replayed_event = result["events"][0]

    assert replayed_event["target_outlet"] == "FOREST_PARK"
    assert replayed_event["checks"]["destination"]["status"] == "passed"
    assert replayed_event["checks"]["operating_window"]["status"] == "not_checked"
