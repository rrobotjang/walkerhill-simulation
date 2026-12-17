
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any


def convert_autonomy_to_replay(
    document: dict[str, Any],
    scenario_date: str | None = None,
) -> dict[str, Any]:

    if not isinstance(document, dict):
        raise ValueError("Autonomy document must be an object")

    meta = document.get("meta")
    run = document.get("run")

    if not isinstance(meta, dict):
        raise ValueError("Autonomy meta must be an object")

    if not isinstance(run, dict):
        raise ValueError("Autonomy run must be an object")

    personas = run.get("personas")

    if not isinstance(personas, dict):
        raise ValueError("run.personas must be an object")

    # 날짜를 추측하지 않는다.
    if scenario_date is None:
        raise ValueError(
            "Scenario date is required. Supply --date YYYY-MM-DD"
        )

    parsed_date = date.fromisoformat(scenario_date)

    events: list[dict[str, Any]] = []

    for persona_id, persona in personas.items():

        if not isinstance(persona, dict):
            continue

        log = persona.get("log")

        if not isinstance(log, list):
            continue

        previous_location = "UNKNOWN"

        for index, item in enumerate(log, start=1):

            if not isinstance(item, dict):
                continue

            start_time = item.get("t")
            end_time = item.get("e")
            action = item.get("act")
            location = item.get("loc")

            if not all(
                isinstance(value, str) and value
                for value in (start_time, end_time, action, location)
            ):
                continue

            # 시간 형식 검증
            try:
                start_dt = datetime.fromisoformat(
                    f"{parsed_date.isoformat()}T{start_time}:00+09:00"
                )
                end_dt = datetime.fromisoformat(
                    f"{parsed_date.isoformat()}T{end_time}:00+09:00"
                )
            except ValueError:
                continue

            if end_dt < start_dt:
                raise ValueError(
                    f"{persona_id}: event {index} ends before it starts"
                )

            charge = item.get("charge")

            # 지출이 명확한 숫자일 때만 기록한다.
            if isinstance(charge, (int, float)) and not isinstance(charge, bool):
                spend = charge
            else:
                spend = None

            response = {
                "decision": action,
                "location": location,
            }

            if spend is not None:
                response["spend"] = spend

            events.append({
                "event_id": (
                    f"EVT_{run.get('mode', 'unknown')}_"
                    f"{persona_id}_{index:03d}"
                ),
                "timestamp": start_dt.isoformat(),
                "mode": str(run.get("mode", "unknown")),
                "trigger": item.get("source", "unknown"),
                "api_call_record": {
                    "llm_raw_response": json.dumps(
                        response,
                        ensure_ascii=False,
                    )
                },
                "state_snapshot_before": {
                    "location": previous_location,
                },
                "state_snapshot_after": {
                    "location": location,
                },
            })

            previous_location = location

    if not events:
        raise ValueError("No convertible autonomy events found")

    return {
        "simulation_metadata": {
            "project": "walkerhill-simulation",
            "version": str(meta.get("version", "unknown")),
            "max_rounds": None,
            "source": "autonomy",
            "source_mode": run.get("mode"),
            "scenario_date": parsed_date.isoformat(),
        },
        "replay_event_stream": events,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert Autonomy JSON to Replay JSON"
    )
    parser.add_argument("input_json", type=Path)
    parser.add_argument("output_json", type=Path)
    parser.add_argument("--date", required=True)

    args = parser.parse_args()

    document = json.loads(
        args.input_json.read_text(encoding="utf-8")
    )

    replay_document = convert_autonomy_to_replay(
        document,
        scenario_date=args.date,
    )

    args.output_json.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    args.output_json.write_text(
        json.dumps(
            replay_document,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("Replay JSON generated:", args.output_json)
    print(
        "Events:",
        len(replay_document["replay_event_stream"]),
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
