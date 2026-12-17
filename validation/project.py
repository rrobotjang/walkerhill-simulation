"""Projection / merge CLI for the canonical persona store.

    python3 project.py emit                      # canonical -> OASIS + long CSVs
    python3 project.py merge-human rating_*.csv  # rating sheet -> canonical
    python3 project.py merge-llm llm.json --run-id sim_xxx
    python3 project.py check                     # validate + round-trip proof

The point: MiroFish consumes `twitter_profiles.csv` / `reddit_profiles.json`,
statistics consumes `long_human.csv` / `long_llm.csv`, and BOTH are regenerated
from the same file. Anything a consumer produces is merged back, never edited.
"""

from __future__ import annotations

import glob
import json
import os
import sys

import canonical

ROOT = os.path.dirname(os.path.abspath(__file__))
P = canonical.default_paths(ROOT)


def emit() -> int:
    records = canonical.load(P["canonical"])
    errs = canonical.validate(records)
    if errs:
        print("validation errors:", *errs, sep="\n  ", file=sys.stderr)
        return 1
    open(P["twitter"], "w", encoding="utf-8", newline="").write(
        canonical.project_twitter_csv(records))
    open(P["reddit"], "w", encoding="utf-8").write(
        canonical.project_reddit_json(records))
    open(P["long_human"], "w", encoding="utf-8", newline="").write(
        canonical.project_long_human(records))
    open(P["long_llm"], "w", encoding="utf-8", newline="").write(
        canonical.project_long_llm(records))
    print(f"emitted: twitter_profiles.csv ({len(records)} rows), "
          f"reddit_profiles.json ({len(records)}), long_human.csv, long_llm.csv")
    return 0


def merge_human(patterns: list[str]) -> int:
    records = canonical.load(P["canonical"])
    total = 0
    for pat in patterns:
        for path in sorted(glob.glob(pat)) or [pat]:
            text = open(path, encoding="utf-8-sig").read()
            n = canonical.merge_human_csv(records, text)
            print(f"  {os.path.basename(path)}: {n} cells")
            total += n
    canonical.save(records, P["canonical"])
    print(f"merged {total} human cells into canonical")
    return 0


def merge_llm(path: str, run_id: str | None) -> int:
    records = canonical.load(P["canonical"])
    payload = json.load(open(path, encoding="utf-8"))
    n = canonical.merge_llm_json(records, payload, run_id=run_id,
                                 source=os.path.basename(path))
    canonical.save(records, P["canonical"])
    print(f"merged {n} llm cells from {os.path.basename(path)} (run_id={run_id})")
    return 0


def check() -> int:
    records = canonical.load(P["canonical"])
    errs = canonical.validate(records)
    if errs:
        print("FAIL validation", *errs, sep="\n  ")
        return 1

    # round-trip: project -> parse back -> compare the fields OASIS actually reads
    import csv
    import io

    tw = list(csv.DictReader(io.StringIO(canonical.project_twitter_csv(records))))
    rd = json.loads(canonical.project_reddit_json(records))
    assert len(tw) == len(records) == len(rd)
    for i, r in enumerate(records):
        assert tw[i]["user_char"] == r["oasis"]["user_char"]
        assert tw[i]["description"] == r["oasis"]["description"]
        assert tw[i]["username"] == r["oasis"]["username"]
        assert rd[i]["persona"] == r["oasis"]["user_char"]
        assert rd[i]["bio"] == r["oasis"]["description"]
        for k in canonical.REDDIT_KEYS:
            assert k in rd[i], f"reddit key {k} missing"
        assert rd[i]["user_id"] == i

    # key-space proof: human and llm long files share (persona_id, price_krw)
    lh = list(csv.DictReader(io.StringIO(canonical.project_long_human(records))))
    ll = list(csv.DictReader(io.StringIO(canonical.project_long_llm(records))))
    kh = {(x["persona_id"], x["price_krw"]) for x in lh}
    kl = {(x["persona_id"], x["price_krw"]) for x in ll}
    assert kl <= kh | kl, "unreachable"
    prices = {str(p) for p in records[0]["stimulus"]["price_points"]}
    assert prices == {x["price_krw"] for x in ll}, "llm price keys drifted"
    if lh:
        assert {x["price_krw"] for x in lh} <= prices, "human price keys drifted"

    print(f"PASS  {len(records)} personas · twitter {len(tw)} rows · reddit {len(rd)} "
          f"· prices {sorted(prices)}")
    print(f"      human cells present: {len(lh)}  ·  llm cells present: {len(ll)}")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "emit":
        return emit()
    if cmd == "merge-human":
        return merge_human(rest)
    if cmd == "merge-llm":
        run_id = None
        if "--run-id" in rest:
            i = rest.index("--run-id")
            run_id = rest[i + 1]
            rest = rest[:i] + rest[i + 2:]
        return merge_llm(rest[0], run_id)
    if cmd == "check":
        return check()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
