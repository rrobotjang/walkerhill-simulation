import argparse
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
SCEN_DIR = "/Users/robotjang/walkerhilling/walkerhilling/scenarios"
SCENARIO_ID = "S01_revenue_max_winter"
TC = {27: 2.052, 26: 2.056, 25: 2.060, 24: 2.064, 20: 2.086, 15: 2.131, 10: 2.228, 5: 2.571}

TOPICS = {
    "가격부담": ["비싸", "부담", "가격", "금액", "고가", "비용"],
    "자격불일치": ["전용", "조건", "자격", "맞지", "해당"],
    "가족아이": ["가족", "아이", "아동", "아이와", "4인", "자녀"],
    "시간제약": ["19시", "시간", "늦", "야식", "저녁"],
    "주류": ["주류", "술", "와인", "스파클링", "음주"],
    "조식": ["조식", "아침", "뷔페"],
    "크레딧": ["크레딧", "포인트", "할인"],
    "실속": ["실속", "합리", "가성비", "혜택"],
}


def load_catalog():
    for p in sorted(os.listdir(SCEN_DIR)):
        if p.endswith(".json"):
            try:
                d = json.load(open(os.path.join(SCEN_DIR, p), encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if d.get("scenario_id") == SCENARIO_ID:
                return d
    raise SystemExit("scenario not found")


def ci95(vals):
    n = len(vals)
    if n < 2:
        return (None, None)
    m = sum(vals) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in vals) / (n - 1))
    t = TC.get(n - 1, 2.0)
    h = t * sd / math.sqrt(n)
    return (m - h, m + h)


def code_topics(text):
    hits = []
    for topic, kws in TOPICS.items():
        if any(k in text for k in kws):
            hits.append(topic)
    return hits


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--inp", default=os.path.join(ROOT, "elicitation.jsonl"))
    ap.add_argument("--json-out", default=os.path.join(ROOT, "elicitation_summary.json"))
    a = ap.parse_args(argv)

    cat = load_catalog()
    prods = {p["sku_id"]: p for p in cat["products"]}
    ids = [p["sku_id"] for p in cat["products"]]
    room_ids = [i for i in ids if prods[i]["billing_unit"] == "ROOM"]
    order_ids = [i for i in ids if prods[i]["billing_unit"] == "ORDER"]

    rows = [json.loads(l) for l in open(a.inp, encoding="utf-8") if l.strip()]
    ok = [r for r in rows if r.get("error") is None and r.get("scores")]
    n = len(ok)
    print(f"응답 {len(rows)}건 중 유효 {n}건\n")

    print("=" * 78)
    print("정량 1. 자격률 (eligible)")
    print("=" * 78)
    elig = {}
    for i in ids:
        k = sum(1 for r in ok if r["scores"][i]["eligible"])
        elig[i] = k
        print(f"  {i:<24} {k:>2}/{n}  {k/n:>6.1%}   {prods[i]['eligibility_condition']}")

    print("\n" + "=" * 78)
    print("정량 2. 자격자 내 구매확률")
    print("=" * 78)
    print(f"  {'SKU':<24}{'n_elig':>7}{'mean':>7}{'median':>8}{'95%CI':>18}{'exact0':>8}")
    pstats = {}
    for i in ids:
        v = [r["scores"][i]["p_buy"] for r in ok if r["scores"][i]["eligible"]]
        if v:
            m = sum(v) / len(v)
            sv = sorted(v)
            med = sv[len(sv) // 2] if len(sv) % 2 else (sv[len(sv) // 2 - 1] + sv[len(sv) // 2]) / 2
            lo, hi = ci95(v)
            z = sum(1 for x in v if x == 0.0)
            pstats[i] = {"n": len(v), "mean": m, "median": med, "ci": [lo, hi]}
            print(f"  {i:<24}{len(v):>7}{m:>7.3f}{med:>8.2f}   [{lo:.3f},{hi:.3f}]{z:>8}")
        else:
            pstats[i] = {"n": 0, "mean": None}
            print(f"  {i:<24}{0:>7}{'—':>7}")

    print("\n" + "=" * 78)
    print("정량 3. 객실 패키지 선택 (ROOM 단위 3종은 상호배타)")
    print("=" * 78)
    ch = Counter(r["chosen_package"] for r in ok)
    rev_pkg = 0.0
    for i in room_ids + ["none"]:
        share = ch.get(i, 0) / n
        price = prods[i]["unit_price_krw"] if i != "none" else 0
        rev_pkg += share * price
        label = prods[i]["label"] if i != "none" else "선택 없음"
        print(f"  {i:<24}{ch.get(i,0):>3}명 {share:>7.1%}  ×{price:>9,}원  = {share*price:>10,.0f}원   {label}")

    print("\n" + "=" * 78)
    print("정량 4. 주문 단위 애드온 (002)")
    print("=" * 78)
    ad = [r["p_addon"] for r in ok if r.get("p_addon") is not None]
    ad_m = sum(ad) / len(ad) if ad else 0
    lo, hi = ci95(ad) if len(ad) > 1 else (None, None)
    print(f"  p_addon 평균 {ad_m:.3f}  95%CI [{lo:.3f},{hi:.3f}]  n={len(ad)}")
    print(f"  가격 60,000원 → 기대 기여 {ad_m*60000:,.0f}원/예약")

    print("\n" + "=" * 78)
    print("정량 5. 예약 1건당 기대 매출")
    print("=" * 78)
    total = rev_pkg + ad_m * 60000
    print(f"  객실 패키지 기대값 {rev_pkg:>12,.0f}원")
    print(f"  애드온 기대값     {ad_m*60000:>12,.0f}원")
    print(f"  합계              {total:>12,.0f}원 / 예약")
    base = min(prods[i]["unit_price_krw"] for i in room_ids)
    print(f"  참고: 최저가 패키지 전원선택 시 {base:,.0f}원 → 차이 {total-base:+,.0f}원")

    print("\n" + "=" * 78)
    print("정량 6. 단독 제공 시 SKU별 기대 기여 (배타성 무시, 상한 추정)")
    print("=" * 78)
    for i in ids:
        s = pstats[i]
        if s["mean"] is None:
            continue
        contrib = (elig[i] / n) * s["mean"] * prods[i]["unit_price_krw"]
        print(f"  {i:<24} {elig[i]/n:>6.1%} × {s['mean']:.3f} × {prods[i]['unit_price_krw']:>9,} = {contrib:>10,.0f}원")

    print("\n" + "=" * 78)
    print("정량 7. 내적 일관성 (chosen vs p_buy 최댓값)")
    print("=" * 78)
    mism = []
    for r in ok:
        cand = [(r["scores"][i]["p_buy"], i) for i in room_ids if r["scores"][i]["eligible"]]
        if not cand:
            continue
        best = max(cand)[1]
        if r["chosen_package"] not in (best, "none"):
            mism.append((r["persona_id"], r["chosen_package"], best))
    print(f"  불일치 {len(mism)}/{n}건")
    for pid, got, exp in mism[:6]:
        print(f"    {pid:<12} 선택={got.replace('WH-S01-','')}  최고확률={exp.replace('WH-S01-','')}")

    print("\n" + "=" * 78)
    print("정성. 사유 코드 빈도 (SKU별)")
    print("=" * 78)
    topic_by_sku = defaultdict(Counter)
    for r in ok:
        for i in ids:
            for t in code_topics(r["scores"][i]["reason"]):
                topic_by_sku[i][t] += 1
    allt = sorted({t for c in topic_by_sku.values() for t in c})
    print(f"  {'SKU':<24}" + "".join(f"{t:>10}" for t in allt))
    for i in ids:
        print(f"  {i:<24}" + "".join(f"{topic_by_sku[i].get(t,0):>10}" for t in allt))

    print("\n" + "=" * 78)
    print("정성. 대표 사유 (SKU별 최다 빈도 인용)")
    print("=" * 78)
    for i in ids:
        quotes = [(r["scores"][i]["reason"], r["persona_id"]) for r in ok
                  if r["scores"][i]["eligible"] and r["scores"][i]["reason"]]
        if quotes:
            q, pid = max(quotes, key=lambda x: len(x[0]))
            print(f"\n  [{i}] ({pid}) {q[:160]}")

    summary = {
        "scenario_id": SCENARIO_ID,
        "n_valid": n,
        "eligibility": {i: elig[i] / n for i in ids},
        "p_buy": pstats,
        "chosen": dict(ch),
        "p_addon_mean": ad_m,
        "expected_revenue_per_booking_krw": total,
        "package_revenue_krw": rev_pkg,
        "addon_revenue_krw": ad_m * 60000,
        "consistency_mismatch": len(mism),
        "topics": {i: dict(topic_by_sku[i]) for i in ids},
    }
    json.dump(summary, open(a.json_out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n저장: {a.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
