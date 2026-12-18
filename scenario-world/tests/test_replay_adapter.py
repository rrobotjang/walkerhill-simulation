from __future__ import annotations

import json

import pytest

from scenario_world.replay import replay_scenario
from scenario_world.replay_adapter import convert_autonomy_to_replay


def _event(event_id: str, timestamp: str, amount: int) -> dict:
    step = {
        "rationale": "Test visit",
        "action": "visit_and_spend",
        "target": "FOREST_PARK",
        "time": timestamp,
        "detail": "Wine fair",
        "amount_krw": amount,
        "summary_note": "",
    }

    return {
        "event_id": event_id,
        "round": 1,
        "timestamp": timestamp,
        "mode": "many",
        "trigger": "WINE_FAIR",
        "state_snapshot_before": {
            "location": "HOTEL_GATE",
            "current_time": "12:00",
            "spent_krw": 0,
            "visited_venues": [],
        },
        "state_snapshot_after": {
            "location": "FOREST_PARK",
            "current_time": timestamp,
            "spent_krw": amount,
            "visited_venues": ["FOREST_PARK"],
        },
        "api_call_record": {
            "llm_raw_response": json.dumps(step, ensure_ascii=False),
            "model": "test-model",
        },
        "invariant_check_result": "RECORDED",
    }


@pytest.fixture
def autonomy_document():
    return {
        "mode": "many",
        "engine": {
            "version": "scenario_world_llm_react_v1",
        },
        "personas": {
            "persona_a": {
                "replay_event_stream": [
                    _event("CURRENT_02", "14:00", 1000),
                    _event("CURRENT_01", "13:00", 500),
                ],
            },
        },
        "baseline": {
            "persona_a": {
                "log": [],
                "summary": {},
                "replay_event_stream": [
                    _event("BASELINE_01", "12:30", 300),
                ],
            },
        },
    }


def test_adapter_preserves_current_native_events(autonomy_document):
    result = convert_autonomy_to_replay(
        autonomy_document,
        branch="current",
    )

    events = result["replay_event_stream"]

    assert result["simulation_metadata"]["source_branch"] == "current"
    assert [event["event_id"] for event in events] == [
        "CURRENT_01",
        "CURRENT_02",
    ]
    assert events[0]["state_snapshot_after"]["spent_krw"] == 500
    assert json.loads(
        events[0]["api_call_record"]["llm_raw_response"]
    )["amount_krw"] == 500


def test_adapter_keeps_baseline_separate(autonomy_document):
    result = convert_autonomy_to_replay(
        autonomy_document,
        branch="baseline",
    )

    assert result["simulation_metadata"]["source_branch"] == "baseline"
    assert [
        event["event_id"]
        for event in result["replay_event_stream"]
    ] == ["BASELINE_01"]


def test_adapter_output_is_accepted_by_replay_engine(autonomy_document):
    result = convert_autonomy_to_replay(
        autonomy_document,
        branch="current",
    )

    replay_result = replay_scenario(result)

    assert len(replay_result["events"]) == 2
    assert replay_result["events"][0]["target_outlet"] == "FOREST_PARK"


def test_adapter_rejects_missing_branch_events(autonomy_document):
    autonomy_document["baseline"]["persona_a"]["replay_event_stream"] = []

    with pytest.raises(ValueError, match="No Replay events"):
        convert_autonomy_to_replay(
            autonomy_document,
            branch="baseline",
        )
