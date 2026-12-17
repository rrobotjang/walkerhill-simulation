import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
CANON = os.path.join(ROOT, "personas.canonical.jsonl")
EXPECTED_RATERS = ["이글조", "희지박", "로봇장"]
CATS = ["yes", "no", "na"]


def load_csv(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    out = {}
    rater = None
    for r in rows:
        rater = rater or r["rater"].strip()
        pid = r["persona_id"].strip()
        q1 = (r.get("q1_original_fidelity") or "").strip()
        q2 = (r.get("q2_analytic_suitability") or "").strip()
        if q1 not in CATS or q2 not in CATS:
            continue
        out[pid] = {"q1": q1, "q2": q2, "memo": (r.get("memo") or "").strip()}
    return rater, out


def fleiss(data, field, raters, subjects):
    N = len(subjects)
    n = len(raters)
    if N == 0 or n < 2:
        return None, None
    counts = {s: Counter(data[r].get(s, {}).get(field, "na") for r in raters) for s in subjects}
    P_i = []
    for s in subjects:
        c = counts[s]
        total = sum(c.values())
        if total < 2:
            continue
        P_i.append((sum(v * v for v in c.values()) - total) / (total * (total - 1)))
    if not P_i:
        return None, None
    P_bar = sum(P_i) / len(P_i)
    p_j = {k: sum(counts[s].get(k, 0) for s in subjects) / (N * n) for k in CATS}
    P_e = sum(v * v for v in p_j.values())
    if P_e == 1:
        return P_bar, None
    return P_bar, (P_bar - P_e) / (1 - P_e)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("csvs", nargs="+")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--rule", choices=["unanimous", "majority"], default="unanimous")
    a = ap.parse_args(argv)

    data = {}
    seen = []
    for p in a.csvs:
        rater, rows = load_csv(p)
        if not rater:
            print(f"skip {p}: no rows", file=sys.stderr)
            continue
        data[rater] = rows
        seen.append((rater, len(rows)))

    print("=== 제출 현황 ===")
    for r, n in seen:
        print(f"  {r:<8} {n}명")
    missing = [r for r in EXPECTED_RATERS if r not in data]
    if missing:
        print(f"  미제출: {missing}")

    raters = [r for r in EXPECTED_RATERS if r in data] or list(data.keys())
    if len(raters) < 2:
        print(f"\n평가자 {len(raters)}명만 제출 — 일치도(kappa)는 계산하지 않고 판정만 기록합니다.")

    subjects = sorted(set.intersection(*[set(data[r].keys()) for r in raters]))
    print(f"\n공통 응답 페르소나: {len(subjects)}명")

    canon = {json.loads(l)["persona_id"]: json.loads(l)
             for l in open(CANON, encoding="utf-8") if l.strip()}

    print("\n" + "=" * 84)
    print("페르소나별 판정")
    print("=" * 84)
    print(f"{'persona':<12}{'Q1 일치/불일치/불가':<22}{'Q2 적합/부적합/불가':<22}{'판정'}")
    verdicts = {}
    for s in subjects:
        c1 = Counter(data[r][s]["q1"] for r in raters)
        c2 = Counter(data[r][s]["q2"] for r in raters)
        if a.rule == "unanimous":
            ok = c1["yes"] == len(raters) and c2["yes"] == len(raters)
            bad = c1["no"] > 0 or c2["no"] > 0
        else:
            ok = c1["yes"] * 2 > len(raters) and c2["yes"] * 2 > len(raters)
            bad = c1["no"] * 2 > len(raters) or c2["no"] * 2 > len(raters)
        v = "승인" if ok else ("부적격" if bad else "불확실")
        verdicts[s] = v
        print(f"{s:<12}{c1['yes']}/{c1['no']}/{c1['na']:<16}{c2['yes']}/{c2['no']}/{c2['na']:<16}{v}")

    print("\n" + "=" * 84)
    print("평가자 간 일치도 (Fleiss kappa, 3범주)")
    print("=" * 84)
    for field, name in (("q1", "원문 정합성"), ("q2", "분석 적합성")):
        P_bar, kappa = fleiss(data, field, raters, subjects)
        if kappa is None:
            print(f"  {name:<12} 계산 불가")
        else:
            grade = ("거의 완전" if kappa >= .81 else "상당" if kappa >= .61 else
                     "보통" if kappa >= .41 else "낮음" if kappa >= .21 else "미미")
            print(f"  {name:<12} P_bar={P_bar:.3f}  kappa={kappa:.3f}  ({grade})")

    tally = Counter(verdicts.values())
    print("\n" + "=" * 84)
    print("최종")
    print("=" * 84)
    print(f"  규칙: {a.rule}")
    print(f"  승인 {tally['승인']}명 / 부적격 {tally['부적격']}명 / 불확실 {tally['불확실']}명")

    if a.write:
        n = 0
        for s, v in verdicts.items():
            if s not in canon:
                continue
            canon[s]["provenance"]["human_semantic_approval"] = (v == "승인")
            canon[s]["provenance"]["analytic_suitability"] = (v == "승인")
            canon[s]["provenance"]["approval_rule"] = a.rule
            canon[s]["provenance"]["approval_raters"] = raters
            n += 1
        with open(CANON, "w", encoding="utf-8") as f:
            for r in canon.values():
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"\n  canonical 갱신: {n}명")
    else:
        print("\n  (--write 없음: 파일 미변경)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
