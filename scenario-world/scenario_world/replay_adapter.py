from __future__ import annotations

import argparse
import json
from copy import deepcopy
from datetime import datetime, time
from pathlib import Path
from typing import Any


def _event_sort_key(event: dict[str, Any]) -> tuple[int, Any]:
    timestamp = event.get("timestamp")

    if not isinstance(timestamp, str):
        raise ValueError(
            f"Invalid event timestamp: {event.get('event_id')}"
        )

    try:
        return (0, datetime.fromisoformat(timestamp.replace("Z", "+00:00")))
    except ValueError:
        pass

    try:
        return (1, time.fromisoformat(timestamp))
    except ValueError as exc:
        raise ValueError(
            f"Unsupported timestamp {timestamp!r} "
            f"in event {event.get('event_id')}"
        ) from exc


def convert_autonomy_to_replay(
    document: dict[str, Any],
    branch: str = "current",
) -> dict[str, Any]:
    """Convert native Autonomy event streams into a Replay document.

    Current and baseline are separate executions and must be replayed
    independently.
    """
    if not isinstance(document, dict):
        raise ValueError("Autonomy document must be an object")

    if branch not in {"current", "baseline"}:
        raise ValueError("branch must be 'current' or 'baseline'")

    engine = document.get("engine")
    if not isinstance(engine, dict):
        raise ValueError("Autonomy engine must be an object")

    if branch == "current":
        personas = document.get("personas")
    else:
        personas = document.get("baseline")

    if not isinstance(personas, dict):
        raise ValueError(f"Autonomy {branch} personas must be an object")

    events: list[dict[str, Any]] = []

    for persona_id, persona in personas.items():
        if not isinstance(persona, dict):
            continue

        stream = persona.get("replay_event_stream")
        if not isinstance(stream, list):
            continue

        for event in stream:
            if not isinstance(event, dict):
                continue

            required = (
                "event_id",
                "timestamp",
                "mode",
                "state_snapshot_before",
                "state_snapshot_after",
                "api_call_record",
            )
            missing = [key for key in required if key not in event]

            if missing:
                raise ValueError(
                    f"{branch}/{persona_id}: event missing fields {missing}"
                )

            events.append(deepcopy(event))

    if not events:
        raise ValueError(
            f"No Replay events found for branch={branch!r}"
        )

    events.sort(key=_event_sort_key)

    return {
        "simulation_metadata": {
            "project": "walkerhill-simulation",
            "version": str(engine.get("version", "unknown")),
            "max_rounds": None,
            "source": "autonomy",
            "source_mode": document.get("mode"),
            "source_branch": branch,
        },
        "replay_event_stream": events,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert Autonomy JSON to Replay JSON"
    )
    parser.add_argument("input_json", type=Path)
    parser.add_argument("output_json", type=Path)
    parser.add_argument(
        "--branch",
        choices=("current", "baseline"),
        default="current",
    )

    args = parser.parse_args()

    document = json.loads(
        args.input_json.read_text(encoding="utf-8")
    )

    replay_document = convert_autonomy_to_replay(
        document,
        branch=args.branch,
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
    print("Branch:", args.branch)
    print("Events:", len(replay_document["replay_event_stream"]))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
