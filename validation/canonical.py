"""Canonical persona store: the single source of truth shared by OASIS and analysis.

Design contract
---------------
One JSONL file (`personas.canonical.jsonl`), one object per persona.
Every consumer is a *projection* of this file, and every result is *merged back*
into it under the same keys. That is what makes the MiroFish/OASIS side and the
statistics side mutually exchangeable.

Key space shared by both sides:  record["price_points"]  ->  human/llm dict keys

    canonical record
      persona_id
      oasis      : user_id, username, name, user_char, description, bio, persona,
                   age, gender, mbti, country, profession, interested_topics,
                   karma, created_at
      provenance : tier, list_line, signature, reason, fact_ids, evidence_file,
                   source_post_ids, runnable, team_status
      stimulus   : scenario_id, product, base_price_krw, price_points, question
      human      : raters{name->{price->intention}}, mean{price->float}
      llm        : run_id, source, intention{price->int}, pmf{price->[5 probs]},
                   raw_response{price->str}

Only stdlib. No numpy.
"""

from __future__ import annotations

import csv
import io
import json
import os
from typing import Any

SCHEMA_VERSION = "1.0"

# --- OASIS field contract (verified against oasis.social_agent.agents_generator) ---
# generate_twitter_agent_graph reads ONLY: username, description, user_char
# generate_reddit_agent_graph  reads ONLY: persona, mbti, gender, age, country,
#                                          username, bio     (hard indexed -> keys must exist)
TWITTER_COLS = ["user_id", "name", "username", "user_char", "description"]
REDDIT_KEYS = [
    "user_id", "username", "name", "bio", "persona", "karma", "created_at",
    "age", "gender", "mbti", "country", "profession", "interested_topics",
]


# --------------------------------------------------------------------------- #
# load / save
# --------------------------------------------------------------------------- #
def load(path: str) -> list[dict[str, Any]]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def save(records: list[dict[str, Any]], path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #
def validate(records: list[dict[str, Any]]) -> list[str]:
    errs: list[str] = []
    ids = [r["persona_id"] for r in records]
    if len(ids) != len(set(ids)):
        errs.append("duplicate persona_id")
    for i, r in enumerate(records):
        p = r.get("persona_id", f"#{i}")
        for k in ("persona_id", "oasis", "provenance", "stimulus", "human", "llm"):
            if k not in r:
                errs.append(f"{p}: missing {k}")
        o = r.get("oasis", {})
        for k in REDDIT_KEYS:
            if k not in o:
                errs.append(f"{p}: oasis.{k} missing (reddit hard-indexes it)")
        for k in TWITTER_COLS:
            if k not in o:
                errs.append(f"{p}: oasis.{k} missing (twitter column)")
        if o.get("user_char") != o.get("persona"):
            errs.append(f"{p}: user_char != persona (projection drift)")
        if o.get("description") != o.get("bio"):
            errs.append(f"{p}: description != bio (projection drift)")
        prices = {str(x) for x in r["stimulus"]["price_points"]}
        for key in (r["llm"].get("intention") or {}):
            if key not in prices:
                errs.append(f"{p}: llm has unknown price key {key}")
        for key in (r["llm"].get("pmf") or {}):
            if key not in prices:
                errs.append(f"{p}: llm.pmf has unknown price key {key}")
        for rater, vals in (r["human"].get("raters") or {}).items():
            for key in vals:
                if key not in prices:
                    errs.append(f"{p}: human[{rater}] has unknown price key {key}")
    return errs


# --------------------------------------------------------------------------- #
# projections: canonical -> consumer
# --------------------------------------------------------------------------- #
def project_twitter_csv(records: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=TWITTER_COLS, quoting=csv.QUOTE_MINIMAL,
                       lineterminator="\n")
    w.writeheader()
    for r in records:
        o = r["oasis"]
        w.writerow({k: o[k] for k in TWITTER_COLS})
    return buf.getvalue()


def project_reddit_json(records: list[dict[str, Any]]) -> str:
    return json.dumps([{k: r["oasis"][k] for k in REDDIT_KEYS} for r in records],
                      ensure_ascii=False, indent=1)


def project_long_human(records: list[dict[str, Any]]) -> str:
    """Long format for stats. Key columns (persona_id, price_krw) match long_llm."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["persona_id", "tier", "price_krw", "rater", "intention"])
    for r in records:
        for rater, vals in (r["human"].get("raters") or {}).items():
            for price in r["stimulus"]["price_points"]:
                v = vals.get(price)
                w.writerow([r["persona_id"], r["provenance"]["tier"], price,
                            rater, "" if v is None else v])
    return buf.getvalue()


def project_long_llm(records: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["persona_id", "tier", "price_krw", "intention", "pmf_json"])
    for r in records:
        for price in r["stimulus"]["price_points"]:
            v = (r["llm"].get("intention") or {}).get(price)
            pmf = (r["llm"].get("pmf") or {}).get(price)
            w.writerow([r["persona_id"], r["provenance"]["tier"], price,
                        "" if v is None else v,
                        "" if pmf is None else json.dumps(pmf)])
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# merges: consumer -> canonical   (the exchange direction)
# --------------------------------------------------------------------------- #
def merge_human_csv(records: list[dict[str, Any]], csv_text: str) -> int:
    """Ingest rating_<rater>.csv produced by rating-sheet.html. Returns cells set."""
    by_id = {r["persona_id"]: r for r in records}
    n = 0
    for row in csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff"))):
        pid = row["customer_id"].strip()
        r = by_id.get(pid)
        if r is None:
            continue
        price = str(int(row["price_krw"]))
        raw = (row.get("intention") or "").strip()
        if not raw:
            continue
        r["human"].setdefault("raters", {}).setdefault(row["rater"], {})[price] = int(raw)
        n += 1
    _recompute_human_means(records)
    return n


def _recompute_human_means(records: list[dict[str, Any]]) -> None:
    for r in records:
        raters = r["human"].get("raters") or {}
        mean = {}
        for p in r["stimulus"]["price_points"]:
            price = str(p)
            vals = [v[price] for v in raters.values() if price in v]
            if vals:
                mean[price] = round(sum(vals) / len(vals), 4)
        r["human"]["mean"] = mean


def merge_llm_json(records: list[dict[str, Any]], payload: dict[str, Any],
                   run_id: str | None = None, source: str | None = None) -> int:
    """Ingest LLM elicitation. Accepted shapes per persona:

        {"A01": {"599000": 4, "649000": 3, ...}}
        {"A01": {"599000": {"intention": 4, "pmf": [..5..], "raw": "..."}, ...}}
        {"results": {"A01": {...}}}          # wrapped
    """
    if "results" in payload and isinstance(payload["results"], dict):
        payload = payload["results"]
    by_id = {r["persona_id"]: r for r in records}
    n = 0
    for pid, per_price in payload.items():
        r = by_id.get(pid)
        if r is None or not isinstance(per_price, dict):
            continue
        valid = {str(x) for x in r["stimulus"]["price_points"]}
        for price, val in per_price.items():
            price = str(int(price))
            if price not in valid:
                continue
            if isinstance(val, dict):
                if "intention" in val and val["intention"] is not None:
                    r["llm"]["intention"][price] = int(val["intention"])
                    n += 1
                if "pmf" in val and val["pmf"] is not None:
                    r["llm"]["pmf"][price] = [float(x) for x in val["pmf"]]
                if "raw" in val and val["raw"] is not None:
                    r["llm"]["raw_response"][price] = str(val["raw"])
            elif val is not None:
                r["llm"]["intention"][price] = int(val)
                n += 1
        r["llm"]["run_id"] = run_id or r["llm"].get("run_id")
        r["llm"]["source"] = source or r["llm"].get("source")
    return n


def merge_llm_from_db(records: list[dict[str, Any]], db_path: str,
                      run_id: str | None = None) -> int:
    """Best-effort ingest from an OASIS sqlite trace table (action='interview').

    OASIS records interviews as info='{"prompt": ..., "response": ...}'.
    Parsing the free text into a 1-5 intention is intentionally NOT done here --
    that is the extraction step (extract_survey.py) and must stay auditable.
    This function only returns the raw responses so they can be inspected.
    """
    import sqlite3

    con = sqlite3.connect(db_path)
    try:
        rows = con.execute(
            "select user_id, info from trace where action='interview' order by created_at"
        ).fetchall()
    finally:
        con.close()
    out = {}
    for uid, info in rows:
        out.setdefault(str(uid), []).append(info)
    return out


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def price_keys(record: dict[str, Any]) -> list[str]:
    return [str(p) for p in record["stimulus"]["price_points"]]


def blank_human_llm(price_points: list[int]) -> tuple[dict, dict]:
    return (
        {"raters": {}, "mean": {}, "icc": None},
        {"run_id": None, "source": None, "intention": {}, "pmf": {}, "raw_response": {}},
    )


def default_paths(root: str) -> dict[str, str]:
    return {
        "canonical": os.path.join(root, "personas.canonical.jsonl"),
        "twitter": os.path.join(root, "twitter_profiles.csv"),
        "reddit": os.path.join(root, "reddit_profiles.json"),
        "long_human": os.path.join(root, "long_human.csv"),
        "long_llm": os.path.join(root, "long_llm.csv"),
    }
