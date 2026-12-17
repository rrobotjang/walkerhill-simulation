"""Build personas.canonical.jsonl from the human-reviewed 28-person cohort.

Inputs (read-only):
  ../cohort_28.json                                  (projection of 45-customer-review.json)
  /Users/robotjang/Hillink/.../45-customer-review.json   (source_post_ids, runnable)

Design notes
------------
* Demographics (age/gender/mbti) are NOT invented. They are None by design:
  the review artifact carries no demographic field, and fabricating one would
  contaminate exactly the variable paper A ablates. Consequence: any OASIS run
  built from this file is automatically the "demographics-off" condition.
* user_char / persona carry the human-written signature + its source quote, so
  the simulated agent's persona is traceable to a human sentence and an original
  blog phrase. Nothing is added that is not in the review artifact.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys

import canonical

ROOT = os.path.dirname(os.path.abspath(__file__))
REVIEW = "/Users/robotjang/Hillink/hillink/handover/profile45_review/45-customer-review.json"

STIMULUS = {
    "scenario_id": "S01_adult_special_tier",
    "product": "2026 산타 패키지 '휘바 욜루아' + 체류 30분 연장 + 스파클링 와인 1병 (성인 2인, 1박)",
    "base_price_krw": 549000,
    "price_points": [599000, 649000, 699000],
    "question": "이 고객이 아래 가격으로 이 상품을 구매할 의향은? (1=절대 안 산다, 5=반드시 산다)",
}


def _username(pid: str) -> str:
    base = "".join(ch for ch in pid if ch.isalnum())
    return f"{base}_walkerhill"


def _karma(pid: str) -> int:
    h = int(hashlib.sha256(pid.encode()).hexdigest()[:8], 16)
    return 500 + h % 4500


def _user_char(signature: str, reason: str, list_line: str) -> str:
    return (
        f"소비 성향: {signature}\n"
        f"근거 원문: {reason}\n"
        f"방문 요약: {list_line}"
    )


def build() -> list[dict]:
    cohort = json.load(open(os.path.join(ROOT, "cohort_28.json"), encoding="utf-8"))
    review = {r["customer_id"]: r for r in json.load(open(REVIEW, encoding="utf-8"))}

    records: list[dict] = []
    for i, c in enumerate(cohort):
        pid = c["customer_id"]
        src = review.get(pid, {})
        uc = _user_char(c["signature"], c["reason"], c["list_line"])
        human, llm = canonical.blank_human_llm(STIMULUS["price_points"])
        records.append({
            "schema_version": canonical.SCHEMA_VERSION,
            "persona_id": pid,
            "display_number": c.get("display_number", ""),
            "oasis": {
                "user_id": i,
                "username": _username(pid),
                "name": pid,
                # twitter reads these three
                "user_char": uc,
                "description": c["list_line"],
                # reddit reads these (hard-indexed -> must exist)
                "bio": c["list_line"],
                "persona": uc,
                "age": None,
                "gender": None,
                "mbti": None,
                "country": "KR",
                "profession": None,
                "interested_topics": [],
                "karma": _karma(pid),
                "created_at": "2026-11-28",
            },
            "provenance": {
                "tier": c["tier"],
                "team_status": c.get("team_status", ""),
                "list_line": c["list_line"],
                "signature": c["signature"],
                "reason": c["reason"],
                "fact_ids": [x for x in (c.get("fact_ids") or "").split() if x],
                "evidence_file": c.get("evidence_file", ""),
                "source_post_ids": src.get("source_post_ids", []),
                "runnable": bool(src.get("runnable", True)),
                "human_semantic_approval": bool(src.get("human_semantic_approval", False)),
            },
            "stimulus": dict(STIMULUS),
            "human": human,
            "llm": llm,
        })
    return records


def main() -> int:
    records = build()
    errs = canonical.validate(records)
    if errs:
        print("VALIDATION FAILED", file=sys.stderr)
        for e in errs:
            print("  -", e, file=sys.stderr)
        return 1
    out = os.path.join(ROOT, "personas.canonical.jsonl")
    canonical.save(records, out)
    print(f"wrote {out}  ({len(records)} personas, 0 validation errors)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
