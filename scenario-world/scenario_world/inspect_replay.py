
import json
import sys
from pathlib import Path

EVENT_ID = "EVT_WINT_REJECT_A19"

if len(sys.argv) < 2:
    print("Usage: python inspect_replay.py scenario.json")
    raise SystemExit(1)

path = Path(sys.argv[1])
document = json.loads(path.read_text(encoding="utf-8"))

events = document.get("replay_event_stream", [])

for event in events:
    if not isinstance(event, dict):
        continue

    if event.get("event_id") != EVENT_ID:
        continue

    print(f"\nFound event: {EVENT_ID}")

    for key in ("state_snapshot_before", "state_snapshot_after"):
        value = event.get(key)

        print(f"\n{key}")
        print("Type:", type(value).__name__)
        print("Value:", repr(value))

        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                print("Decoded type:", type(parsed).__name__)
                print("Decoded value:", repr(parsed))
            except json.JSONDecodeError:
                print("Invalid JSON string")

    break
else:
    print(f"Event not found: {EVENT_ID}")
