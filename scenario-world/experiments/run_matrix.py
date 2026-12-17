"""Run a reproducible persona x intervention x seed matrix against HILLINK."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scenario_world.hillink import HillinkClient, HillinkError  # noqa: E402
from scenario_world.config import Settings  # noqa: E402

ALLOWED_INTERVENTIONS = ("none", "wine_fair_1300", "pool_check", "pizzahill_full")
CSV_FIELDS = (
    "experiment",
    "key",
    "persona_id",
    "intervention",
    "seed",
    "compare",
    "status",
    "action_count",
    "spend_krw",
    "completed",
    "compare_class",
    "inputs_sha",
    "engine_version",
    "latency_ms",
    "error",
    "ran_at",
)


@dataclass(frozen=True, slots=True)
class RunSpec:
    persona_id: str
    intervention: str
    seed: int
    compare: bool

    @property
    def key(self) -> str:
        return f"{self.persona_id}|{self.intervention}|{self.seed}"


def _string_list(data: dict[str, Any], field: str, *, required: bool = True) -> list[str]:
    value = data.get(field)
    if value is None and not required:
        return []
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a non-empty list")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{field} must contain non-empty strings")
    items = [item.strip() for item in value]
    if len(items) != len(set(items)):
        raise ValueError(f"{field} must be unique")
    return items


def load_matrix(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("matrix must be a JSON object")
    return data


def expand_matrix(data: dict[str, Any]) -> list[RunSpec]:
    personas = _string_list(data, "personas")
    interventions = _string_list(data, "interventions")
    bad = [item for item in interventions if item not in ALLOWED_INTERVENTIONS]
    if bad:
        raise ValueError(f"unknown interventions: {bad}; allowed: {list(ALLOWED_INTERVENTIONS)}")

    raw_seeds = data.get("seeds", [0])
    if not isinstance(raw_seeds, list) or not raw_seeds:
        raise ValueError("seeds must be a non-empty list")
    seeds: list[int] = []
    for seed in raw_seeds:
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 9999:
            raise ValueError("seeds must be integers in 0..9999")
        seeds.append(seed)
    if len(seeds) != len(set(seeds)):
        raise ValueError("seeds must be unique")

    compare = data.get("compare", False)
    if not isinstance(compare, bool):
        raise ValueError("compare must be a boolean")

    return [
        RunSpec(persona_id=persona, intervention=intervention, seed=seed, compare=compare)
        for persona in personas
        for intervention in interventions
        for seed in seeds
    ]


def make_payload(spec: RunSpec) -> dict[str, Any]:
    return {
        "personas": [spec.persona_id],
        "mode": "one",
        "intervention": spec.intervention,
        "compare": spec.compare,
        "seed": spec.seed,
    }


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def record_from_result(
    *,
    experiment: str,
    spec: RunSpec,
    result: dict[str, Any],
    latency_ms: float,
    raw_path: str | None = None,
) -> dict[str, Any]:
    personas = result.get("personas")
    row = personas.get(spec.persona_id) if isinstance(personas, dict) else None
    row = row if isinstance(row, dict) else {}
    summary = row.get("summary") if isinstance(row.get("summary"), dict) else {}
    compare_rows = result.get("compare") if isinstance(result.get("compare"), dict) else {}
    comparison = compare_rows.get(spec.persona_id)
    comparison = comparison if isinstance(comparison, dict) else {}
    engine = result.get("engine") if isinstance(result.get("engine"), dict) else {}

    return {
        "experiment": experiment,
        "key": spec.key,
        "persona_id": spec.persona_id,
        "intervention": spec.intervention,
        "seed": spec.seed,
        "compare": spec.compare,
        "status": "ok",
        "action_count": _number(summary.get("n_actions")),
        "spend_krw": _number(summary.get("spent_krw")),
        "completed": summary.get("completed"),
        "compare_class": comparison.get("cls") or comparison.get("class") or "",
        "inputs_sha": result.get("inputs_sha"),
        "engine_version": engine.get("version"),
        "latency_ms": round(latency_ms, 2),
        "error": "",
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "raw_path": raw_path or "",
    }


def error_record(
    *, experiment: str, spec: RunSpec, error: Exception, latency_ms: float
) -> dict[str, Any]:
    return {
        "experiment": experiment,
        "key": spec.key,
        "persona_id": spec.persona_id,
        "intervention": spec.intervention,
        "seed": spec.seed,
        "compare": spec.compare,
        "status": "error",
        "action_count": None,
        "spend_krw": None,
        "completed": None,
        "compare_class": "",
        "inputs_sha": None,
        "engine_version": None,
        "latency_ms": round(latency_ms, 2),
        "error": f"{type(error).__name__}: {error}",
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "raw_path": "",
    }


def load_existing(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if isinstance(item, dict) and isinstance(item.get("key"), str):
            records.append(item)
    return records


def append_record(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()


def write_csv(path: Path, records: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(sorted(records, key=lambda item: item["key"]))


def _mean(values: list[Any]) -> float | None:
    numbers = [item for item in values if isinstance(item, (int, float)) and not isinstance(item, bool)]
    return round(float(statistics.fmean(numbers)), 2) if numbers else None


def _group_summary(records: list[dict[str, Any]], field: str) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(str(record.get(field) or ""), []).append(record)
    return {
        key: {
            "runs": len(items),
            "ok": sum(item.get("status") == "ok" for item in items),
            "mean_action_count": _mean([item.get("action_count") for item in items]),
            "mean_spend_krw": _mean([item.get("spend_krw") for item in items]),
        }
        for key, items in sorted(groups.items())
    }


def summarize(experiment: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [item for item in records if item.get("status") == "ok"]
    errors = [item for item in records if item.get("status") == "error"]
    compare_classes: dict[str, int] = {}
    for item in ok:
        label = str(item.get("compare_class") or "")
        if label:
            compare_classes[label] = compare_classes.get(label, 0) + 1
    return {
        "experiment": experiment,
        "runs": len(records),
        "ok": len(ok),
        "errors": len(errors),
        "mean_action_count": _mean([item.get("action_count") for item in ok]),
        "mean_spend_krw": _mean([item.get("spend_krw") for item in ok]),
        "by_intervention": _group_summary(ok, "intervention"),
        "by_persona": _group_summary(ok, "persona_id"),
        "compare_classes": dict(sorted(compare_classes.items())),
        "error_messages": sorted({str(item.get("error")) for item in errors if item.get("error")}),
    }


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


async def _execute(
    *,
    records: list[dict[str, Any]],
    pending: list[RunSpec],
    experiment: str,
    out_dir: Path,
    base_url: str,
    timeout: float,
    concurrency: int,
    save_raw: bool,
) -> list[dict[str, Any]]:
    runs_path = out_dir / "runs.jsonl"
    raw_dir = out_dir / "raw"
    if save_raw:
        raw_dir.mkdir(exist_ok=True)
    client = HillinkClient(base_url, timeout_s=timeout)
    semaphore = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()

    async def one(spec: RunSpec) -> dict[str, Any]:
        async with semaphore:
            started = time.perf_counter()
            raw_path: str | None = None
            try:
                result = await client.run_autonomy(make_payload(spec))
                if save_raw:
                    path = raw_dir / f"{_safe_name(spec.key)}.json"
                    path.write_text(
                        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    raw_path = str(path)
                record = record_from_result(
                    experiment=experiment,
                    spec=spec,
                    result=result,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    raw_path=raw_path,
                )
            except (HillinkError, ValueError, OSError) as exc:
                record = error_record(
                    experiment=experiment,
                    spec=spec,
                    error=exc,
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
            async with lock:
                append_record(runs_path, record)
                records.append(record)
            return record

    await asyncio.gather(*(one(spec) for spec in pending))
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--timeout", type=float, default=900.0)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--save-raw", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.concurrency < 1:
        raise SystemExit("--concurrency must be >= 1")
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be >= 1")

    data = load_matrix(args.matrix)
    experiment = str(data.get("name") or args.matrix.stem)
    specs = expand_matrix(data)
    if args.limit:
        specs = specs[: args.limit]

    if args.dry_run:
        print(f"{experiment}: {len(specs)} runs")
        for spec in specs[:20]:
            print(spec.key)
        if len(specs) > 20:
            print(f"... {len(specs) - 20} more")
        return 0

    args.out.mkdir(parents=True, exist_ok=True)
    runs_path = args.out / "runs.jsonl"
    if runs_path.exists() and not args.resume:
        raise SystemExit(f"{runs_path} exists; use --resume or choose another --out")
    records = load_existing(runs_path) if args.resume else []
    completed = {str(item.get("key")) for item in records}
    pending = [spec for spec in specs if spec.key not in completed]

    matrix_snapshot = args.out / "matrix.json"
    matrix_snapshot.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    if not pending:
        print(f"{experiment}: nothing to run ({len(records)} existing records)")
    else:
        base_url = args.base_url or Settings.from_env().hillink_base_url
        print(
            f"{experiment}: running {len(pending)} of {len(specs)} "
            f"(concurrency={args.concurrency}, base_url={base_url})"
        )
        records = asyncio.run(
            _execute(
                records=records,
                pending=pending,
                experiment=experiment,
                out_dir=args.out,
                base_url=base_url,
                timeout=args.timeout,
                concurrency=args.concurrency,
                save_raw=args.save_raw,
            )
        )

    write_csv(args.out / "runs.csv", records)
    summary = summarize(experiment, records)
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"{experiment}: {summary['ok']} ok, {summary['errors']} errors; "
        f"wrote {args.out / 'runs.csv'}"
    )
    return 1 if summary["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
