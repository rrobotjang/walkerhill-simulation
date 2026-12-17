"""Lossless ingestion of LLM SKU-score responses.

Handles the real-world mess observed in the wild:
  * three SKU key conventions   WH-S01-ROOMMEAL-001 / WH-S01-ROOM_MEAL-001 / ...
  * two wrapper keys            skuscores / sku_scores
  * single-line and pretty-printed multi-line JSON, plus stray separators
  * agent ids that do not exist in the human-verified cohort

Nothing is dropped. Every cell keeps its raw key next to the canonical key, and
the whole original object is retained under `raw_record`. Non-conforming cells
go to quarantine.jsonl instead of being silently discarded.

    python3 ingest_scores.py samples/scores_raw.txt --scenario <scenario.json>
    python3 ingest_scores.py samples/scores_raw.txt --merge   # into canonical
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from typing import Any

ROOT = os.path.dirname(os.path.abspath(__file__))
CANON = os.path.join(ROOT, "personas.canonical.jsonl")
SCEN_DIR = "/Users/robotjang/walkerhilling/walkerhilling/scenarios"
WRAPPERS = ("skuscores", "sku_scores", "skuScores", "scores", "sku_probabilities")


# --------------------------------------------------------------------------- #
def canon_key(s: str) -> str:
    """WH-S01-ROOMMEAL-001, wh_s01_room_meal_001 -> WHS01ROOMMEAL001"""
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def load_scenario(path: str | None) -> dict[str, dict]:
    """canonical_key -> product. Falls back to the S01 winter scenario."""
    if not path:
        for p in sorted(glob.glob(os.path.join(SCEN_DIR, "*.json"))):
            try:
                d = json.load(open(p, encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if d.get("scenario_id") == "S01_revenue_max_winter":
                path = p
                break
    if not path:
        return {}
    d = json.load(open(path, encoding="utf-8"))
    return {canon_key(p["sku_id"]): p for p in d.get("products", [])}


def iter_json_objects(text: str):
    """Yield every top-level JSON object in a messy stream."""
    dec = json.JSONDecoder()
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i] not in "{[":
            i += 1
        if i >= n:
            return
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        yield obj
        i = end


def parse_record(obj: dict, catalog: dict[str, dict], line_no: int) -> dict[str, Any]:
    agent = (obj.get("agentid") or obj.get("agent_id") or obj.get("agent")
             or obj.get("id"))
    wrapper = next((w for w in WRAPPERS if isinstance(obj.get(w), dict)), None)
    raw_scores = obj.get(wrapper, {}) if wrapper else {}

    scores: dict[str, Any] = {}
    quarantined: list[dict] = []
    for raw_key, raw_val in raw_scores.items():
        ck = canon_key(raw_key)
        prod = catalog.get(ck)
        try:
            p = float(raw_val)
        except (TypeError, ValueError):
            quarantined.append({"raw_key": raw_key, "raw_value": raw_val,
                                "reason": "non-numeric"})
            continue
        if not (0.0 <= p <= 1.0):
            quarantined.append({"raw_key": raw_key, "raw_value": raw_val,
                                "reason": "out_of_range"})
            continue
        entry = {"p": p, "raw_key": raw_key, "key_convention":
                 "canonical" if raw_key == (prod["sku_id"] if prod else raw_key) else "variant"}
        if prod:
            entry["sku_id"] = prod["sku_id"]
            entry["billing_unit"] = prod["billing_unit"]
            entry["unit_price_krw"] = prod["unit_price_krw"]
            entry["role"] = prod["role"]
            entry["eligibility_condition"] = prod["eligibility_condition"]
        else:
            quarantined.append({"raw_key": raw_key, "raw_value": raw_val,
                                "reason": "unknown_sku"})
            continue
        scores[prod["sku_id"]] = entry

    return {
        "agent_id": agent,
        "persona_id": None,            # filled by --merge when it joins the cohort
        "wrapper": wrapper,
        "n_cells": len(scores),
        "scores": scores,
        "quarantined": quarantined,
        "raw_record": obj,             # lossless: original object kept verbatim
        "source_index": line_no,
    }


# --------------------------------------------------------------------------- #
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--scenario", default=None)
    ap.add_argument("--merge", action="store_true", help="also write into canonical")
    ap.add_argument("--out", default=os.path.join(ROOT, "scores.jsonl"))
    ap.add_argument("--quarantine", default=os.path.join(ROOT, "quarantine.jsonl"))
    a = ap.parse_args(argv)

    catalog = load_scenario(a.scenario)
    if not catalog:
        print("no catalog loaded — SKU validation impossible", file=sys.stderr)
        return 2
    text = open(a.input, encoding="utf-8").read()

    records, q_all = [], []
    for i, obj in enumerate(iter_json_objects(text)):
        if not isinstance(obj, dict):
            q_all.append({"reason": "not_object", "raw": obj, "source_index": i})
            continue
        rec = parse_record(obj, catalog, i)
        records.append(rec)
        for q in rec["quarantined"]:
            q_all.append({**q, "agent_id": rec["agent_id"], "source_index": i})

    with open(a.out, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if q_all:
        with open(a.quarantine, "w", encoding="utf-8") as f:
            for q in q_all:
                f.write(json.dumps(q, ensure_ascii=False) + "\n")

    # ---- report ----
    total_cells = sum(r["n_cells"] for r in records)
    print(f"parsed objects      : {len(records)}")
    print(f"cells kept          : {total_cells}")
    print(f"cells quarantined   : {len(q_all)}")
    print(f"wrappers            : {dict((w, sum(1 for r in records if r['wrapper'] == w)) for w in {r['wrapper'] for r in records})}")
    conv: dict[str, int] = {}
    for r in records:
        for e in r["scores"].values():
            conv[e["key_convention"]] = conv.get(e["key_convention"], 0) + 1
    print(f"key conventions     : {conv}")
    print(f"agents with all {len(catalog)} SKUs : "
          f"{sum(1 for r in records if r['n_cells'] == len(catalog))}/{len(records)}")

    # ---- cohort join ----
    if os.path.exists(CANON):
        canon = [json.loads(l) for l in open(CANON, encoding="utf-8") if l.strip()]
        by_id = {c["persona_id"]: c for c in canon}
        joined = [r for r in records if r["agent_id"] in by_id]
        print(f"join to cohort      : {len(joined)}/{len(records)} "
              f"(미조인 agent: {[r['agent_id'] for r in records if r['agent_id'] not in by_id]})")
        if a.merge and joined:
            for r in joined:
                pid = r["agent_id"]
                r["persona_id"] = pid
                for sku, e in r["scores"].items():
                    by_id[pid]["llm"].setdefault("sku_scores", {})[sku] = e["p"]
                by_id[pid]["llm"]["source"] = os.path.basename(a.input)
            with open(CANON, "w", encoding="utf-8") as f:
                for c in canon:
                    f.write(json.dumps(c, ensure_ascii=False) + "\n")
            print(f"merged {len(joined)} agents into canonical")
        elif a.merge:
            print("nothing merged — no agent_id matches the cohort")
    print(f"\nwrote {a.out}" + (f" and {a.quarantine}" if q_all else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
