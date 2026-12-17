"""Run Christmas 2026 package cases through HILLINK's visit engine."""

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

from scenario_world.config import Settings  # noqa: E402
from scenario_world.hillink import HillinkClient, HillinkError  # noqa: E402
from scenario_world.models import ScenarioRequest  # noqa: E402
from scenario_world.products import get_runnable_product  # noqa: E402
from scenario_world.scenario import build_visit_payload  # noqa: E402

CSV_FIELDS = (
    "experiment",
    "key",
    "visit_id",
    "persona_id",
    "package_id",
    "package_label",
    "room_price_krw",
    "start_date",
    "event_enabled",
    "building",
    "party_size",
    "visit_purpose",
    "seed",
    "status",
    "action_count",
    "scene_count",
    "additional_spend_krw",
    "total_spend_krw",
    "completed",
    "engine_version",
    "latency_ms",
    "error",
    "ran_at",
)


@dataclass(frozen=True, slots=True)
class VisitCase:
    persona_id: str
    package_id: str
    start_date: str
    building: str
    party_size: int
    adult_count: int
    child_age_months: int
    visit_purpose: str
    event_enabled: bool
    seed: int

    @property
    def key(self) -> str:
        return f"{self.persona_id}|{self.package_id}|{self.start_date}|{self.seed}"


def _string(data: dict[str, Any], field: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _integer(data: dict[str, Any], field: str) -> int:
    value = data.get(field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    return value


def _boolean(data: dict[str, Any], field: str) -> bool:
    value = data.get(field)
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean")
    return value


def load_matrix(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("matrix must be a JSON object")
    return data


def expand_matrix(data: dict[str, Any]) -> list[VisitCase]:
    raw_cases = data.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("cases must be a non-empty list")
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

    cases: list[VisitCase] = []
    for item in raw_cases:
        if not isinstance(item, dict):
            raise ValueError("each case must be an object")
        base = {
            "persona_id": _string(item, "persona_id"),
            "package_id": _string(item, "package_id"),
            "start_date": _string(item, "start_date"),
            "building": _string(item, "building"),
            "party_size": _integer(item, "party_size"),
            "adult_count": _integer(item, "adult_count"),
            "child_age_months": _integer(item, "child_age_months"),
            "visit_purpose": _string(item, "visit_purpose"),
            "event_enabled": _boolean(item, "event_enabled"),
        }
        for seed in seeds:
            cases.append(VisitCase(**base, seed=seed))
    keys = [case.key for case in cases]
    if len(keys) != len(set(keys)):
        raise ValueError("cases x seeds produced duplicate keys")
    return cases


def make_request(case: VisitCase) -> ScenarioRequest:
    return ScenarioRequest.model_validate(
        {
            "name": f"christmas-{case.package_id}-{case.start_date}",
            "prompt": "Christmas 2026 package experiment",
            "persona_ids": [case.persona_id],
            "package_id": case.package_id,
            "start_date": case.start_date,
            "building": case.building,
            "party_size": case.party_size,
            "adult_count": case.adult_count,
            "child_age_months": case.child_age_months,
            "visit_purpose": case.visit_purpose,
            "event_enabled": case.event_enabled,
            "seed": case.seed,
        }
    )


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def record_from_result(
    *,
    experiment: str,
    case: VisitCase,
    result: dict[str, Any],
    latency_ms: float,
    raw_path: str | None = None,
) -> dict[str, Any]:
    product = get_runnable_product(case.package_id)
    plans = result.get("plans") if isinstance(result.get("plans"), dict) else {}
    plan = plans.get(case.persona_id) if isinstance(plans, dict) else None
    plan = plan if isinstance(plan, dict) else {}
    summary = plan.get("summary") if isinstance(plan.get("summary"), dict) else {}
    additional = _number(summary.get("spent_krw"))
    total = product.price_krw + additional if additional is not None else None
    engine = result.get("engine") if isinstance(result.get("engine"), dict) else {}
    scenes = plan.get("scenes")
    return {
        "experiment": experiment,
        "key": case.key,
        "visit_id": result.get("visit_id"),
        "persona_id": case.persona_id,
        "package_id": case.package_id,
        "package_label": product.label,
        "room_price_krw": product.price_krw,
        "start_date": case.start_date,
        "event_enabled": case.event_enabled,
        "building": case.building,
        "party_size": case.party_size,
        "visit_purpose": case.visit_purpose,
        "seed": case.seed,
        "status": "ok",
        "action_count": _number(summary.get("n_actions")),
        "scene_count": len(scenes) if isinstance(scenes, list) else None,
        "additional_spend_krw": additional,
        "total_spend_krw": total,
        "completed": summary.get("completed"),
        "engine_version": engine.get("version"),
        "latency_ms": round(latency_ms, 2),
        "error": "",
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "raw_path": raw_path or "",
    }


def error_record(
    *, experiment: str, case: VisitCase, error: Exception, latency_ms: float
) -> dict[str, Any]:
    try:
        product = get_runnable_product(case.package_id)
        price = product.price_krw
        label = product.label
    except ValueError:
        price = None
        label = ""
    return {
        "experiment": experiment,
        "key": case.key,
        "visit_id": None,
        "persona_id": case.persona_id,
        "package_id": case.package_id,
        "package_label": label,
        "room_price_krw": price,
        "start_date": case.start_date,
        "event_enabled": case.event_enabled,
        "building": case.building,
        "party_size": case.party_size,
        "visit_purpose": case.visit_purpose,
        "seed": case.seed,
        "status": "error",
        "action_count": None,
        "scene_count": None,
        "additional_spend_krw": None,
        "total_spend_krw": None,
        "completed": None,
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
    numbers = [
        item
        for item in values
        if isinstance(item, (int, float)) and not isinstance(item, bool)
    ]
    return round(float(statistics.fmean(numbers)), 2) if numbers else None


def _group_summary(
    records: list[dict[str, Any]], field: str
) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(str(record.get(field) or ""), []).append(record)
    return {
        key: {
            "runs": len(items),
            "ok": sum(item.get("status") == "ok" for item in items),
            "mean_action_count": _mean([item.get("action_count") for item in items]),
            "mean_additional_spend_krw": _mean(
                [item.get("additional_spend_krw") for item in items]
            ),
            "mean_total_spend_krw": _mean(
                [item.get("total_spend_krw") for item in items]
            ),
        }
        for key, items in sorted(groups.items())
    }


def summarize(experiment: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [item for item in records if item.get("status") == "ok"]
    errors = [item for item in records if item.get("status") == "error"]
    return {
        "experiment": experiment,
        "runs": len(records),
        "ok": len(ok),
        "errors": len(errors),
        "mean_action_count": _mean([item.get("action_count") for item in ok]),
        "mean_additional_spend_krw": _mean(
            [item.get("additional_spend_krw") for item in ok]
        ),
        "mean_total_spend_krw": _mean([item.get("total_spend_krw") for item in ok]),
        "by_package": _group_summary(ok, "package_id"),
        "by_persona": _group_summary(ok, "persona_id"),
        "by_start_date": _group_summary(ok, "start_date"),
        "error_messages": sorted(
            {str(item.get("error")) for item in errors if item.get("error")}
        ),
    }


def _safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


async def _execute(
    *,
    records: list[dict[str, Any]],
    pending: list[VisitCase],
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

    async def one(case: VisitCase) -> dict[str, Any]:
        async with semaphore:
            started = time.perf_counter()
            raw_path: str | None = None
            try:
                request = make_request(case)
                payload = build_visit_payload(request, [case.persona_id])
                result = await client.run_visit(payload)
                if save_raw:
                    path = raw_dir / f"{_safe_name(case.key)}.json"
                    path.write_text(
                        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    raw_path = str(path)
                record = record_from_result(
                    experiment=experiment,
                    case=case,
                    result=result,
                    latency_ms=(time.perf_counter() - started) * 1000,
                    raw_path=raw_path,
                )
            except (HillinkError, ValueError, OSError) as exc:
                record = error_record(
                    experiment=experiment,
                    case=case,
                    error=exc,
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
            async with lock:
                append_record(runs_path, record)
                records.append(record)
            return record

    await asyncio.gather(*(one(case) for case in pending))
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--base-url")
    parser.add_argument("--timeout", type=float, default=900.0)
    parser.add_argument("--concurrency", type=int, default=2)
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
    cases = expand_matrix(data)
    if args.limit:
        cases = cases[: args.limit]

    if args.dry_run:
        print(f"{experiment}: {len(cases)} visit runs")
        for case in cases[:20]:
            print(case.key)
        if len(cases) > 20:
            print(f"... {len(cases) - 20} more")
        return 0

    args.out.mkdir(parents=True, exist_ok=True)
    runs_path = args.out / "runs.jsonl"
    if runs_path.exists() and not args.resume:
        raise SystemExit(f"{runs_path} exists; use --resume or choose another --out")
    records = load_existing(runs_path) if args.resume else []
    completed = {str(item.get("key")) for item in records}
    pending = [case for case in cases if case.key not in completed]

    (args.out / "matrix.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    if not pending:
        print(f"{experiment}: nothing to run ({len(records)} existing records)")
    else:
        base_url = args.base_url or Settings.from_env().hillink_base_url
        print(
            f"{experiment}: running {len(pending)} of {len(cases)} "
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
