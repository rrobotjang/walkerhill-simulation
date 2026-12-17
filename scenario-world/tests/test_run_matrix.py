from __future__ import annotations

import json

import pytest

from experiments.run_matrix import (
    RunSpec,
    expand_matrix,
    load_existing,
    make_payload,
    record_from_result,
    summarize,
)


def test_expand_matrix_covers_all_conditions():
    data = {
        "name": "pilot",
        "personas": ["A02", "A04"],
        "interventions": ["none", "wine_fair_1300"],
        "seeds": [0, 1],
        "compare": True,
    }

    specs = expand_matrix(data)

    assert len(specs) == 8
    assert specs[0] == RunSpec("A02", "none", 0, True)
    assert specs[-1] == RunSpec("A04", "wine_fair_1300", 1, True)
    assert len({spec.key for spec in specs}) == 8


def test_make_payload_uses_hillink_personas_field():
    payload = make_payload(RunSpec("A02", "none", 3, True))

    assert payload == {
        "personas": ["A02"],
        "mode": "one",
        "intervention": "none",
        "compare": True,
        "seed": 3,
    }


def test_expand_matrix_rejects_unknown_intervention():
    data = {
        "personas": ["A02"],
        "interventions": ["not-a-real-intervention"],
        "seeds": [0],
    }

    with pytest.raises(ValueError, match="unknown interventions"):
        expand_matrix(data)


def test_record_from_result_extracts_day_summary():
    spec = RunSpec("A02", "wine_fair_1300", 0, True)
    result = {
        "engine": {"version": "autonomy_v1-test"},
        "inputs_sha": "abc123",
        "personas": {
            "A02": {
                "summary": {
                    "n_actions": 6,
                    "spent_krw": 368000,
                    "completed": True,
                }
            }
        },
        "compare": {
            "A02": {
                "cls": "행사 안내만 확인 · 다른 일정 선택",
            }
        },
    }

    record = record_from_result(
        experiment="pilot",
        spec=spec,
        result=result,
        latency_ms=12.345,
    )

    assert record["status"] == "ok"
    assert record["key"] == "A02|wine_fair_1300|0"
    assert record["action_count"] == 6
    assert record["spend_krw"] == 368000
    assert record["completed"] is True
    assert record["compare_class"] == "행사 안내만 확인 · 다른 일정 선택"
    assert record["inputs_sha"] == "abc123"
    assert record["engine_version"] == "autonomy_v1-test"
    assert record["latency_ms"] == 12.35


def test_load_existing_and_summarize(tmp_path):
    path = tmp_path / "runs.jsonl"
    rows = [
        {
            "experiment": "pilot",
            "key": "A02|none|0",
            "persona_id": "A02",
            "intervention": "none",
            "seed": 0,
            "compare": True,
            "status": "ok",
            "action_count": 6,
            "spend_krw": 100,
            "completed": True,
            "compare_class": "baseline",
            "inputs_sha": "a",
            "engine_version": "v1",
            "latency_ms": 1.0,
            "error": "",
            "ran_at": "2026-01-01T00:00:00+00:00",
        },
        {
            "experiment": "pilot",
            "key": "A04|none|0",
            "persona_id": "A04",
            "intervention": "none",
            "seed": 0,
            "compare": True,
            "status": "ok",
            "action_count": 17,
            "spend_krw": 200,
            "completed": True,
            "compare_class": "baseline",
            "inputs_sha": "b",
            "engine_version": "v1",
            "latency_ms": 2.0,
            "error": "",
            "ran_at": "2026-01-01T00:00:01+00:00",
        },
        {
            "experiment": "pilot",
            "key": "A04|wine_fair_1300|0",
            "persona_id": "A04",
            "intervention": "wine_fair_1300",
            "seed": 0,
            "compare": True,
            "status": "error",
            "action_count": None,
            "spend_krw": None,
            "completed": None,
            "compare_class": "",
            "inputs_sha": None,
            "engine_version": None,
            "latency_ms": 3.0,
            "error": "boom",
            "ran_at": "2026-01-01T00:00:02+00:00",
        },
    ]
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )

    loaded = load_existing(path)
    summary = summarize("pilot", loaded)

    assert len(loaded) == 3
    assert {row["key"] for row in loaded} == {
        "A02|none|0",
        "A04|none|0",
        "A04|wine_fair_1300|0",
    }
    assert summary["runs"] == 3
    assert summary["ok"] == 2
    assert summary["errors"] == 1
    assert summary["mean_action_count"] == 11.5
    assert summary["mean_spend_krw"] == 150.0
    assert summary["by_persona"]["A04"]["runs"] == 1
    assert summary["error_messages"] == ["boom"]
