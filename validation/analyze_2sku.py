import json
import math
import random

random.seed(20261224)
ROOT = "/Users/robotjang/walkerhill-simulation/validation"
URL14 = {"A01", "A02", "A03", "A04", "A05", "A07", "A08", "A10",
         "A12", "N03", "N10", "N13", "WH-00131", "WH-00410"}
P003 = 557000
P002 = 60000
BASELINE_CHEAP = 480000


def load(path):
    rows = [json.loads(l) for l in open(f"{ROOT}/{path}", encoding="utf-8") if l.strip()]
    return [r for r in rows if r.get("error") is None]


def rev2(r):
    return (P003 if r["chosen_package"] == "WH-S01-ROOM_MEAL-003" else 0) + (r.get("p_addon") or 0) * P002


def rev4(r):
    price = {"WH-S01-ROOM_MEAL-001": 480000, "WH-S01-LUX_BAR-001": 507000,
             "WH-S01-ROOM_MEAL-003": 557000}
    return price.get(r["chosen_package"], 0) + (r.get("p_addon") or 0) * P002


def boot(vals, B=10000):
    n = len(vals)
    out = sorted(sum(vals[random.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return out[int(.025 * B)], out[int(.975 * B)]


def boot_paired(a, b, B=10000):
    n = len(a)
    d = []
    for _ in range(B):
        idx = [random.randrange(n) for _ in range(n)]
        d.append(sum(a[i] for i in idx) / n - sum(b[i] for i in idx) / n)
    d.sort()
    return d[int(.025 * B)], d[int(.975 * B)]


def summarize(rows, label):
    n = len(rows)
    p003 = sum(1 for r in rows if r["chosen_package"] == "WH-S01-ROOM_MEAL-003") / n
    none = sum(1 for r in rows if r["chosen_package"] == "none") / n
    p002 = sum((r.get("p_addon") or 0) for r in rows) / n
    inelig = sum(1 for r in rows if not r["scores"].get("WH-S01-ROOM_MEAL-003", {}).get("eligible", True))
    revs = [rev2(r) for r in rows]
    m = sum(revs) / n
    lo, hi = boot(revs)
    return {"label": label, "n": n, "p003": p003, "none": none, "p002": p002,
            "inelig003": inelig, "rev": m, "lo": lo, "hi": hi, "revs": revs}


def main():
    two = load("elicitation_2sku.jsonl")
    four = load("elicitation.jsonl")
    by4 = {r["persona_id"]: r for r in four}

    s28 = summarize(two, "N=28 전체")
    two14 = [r for r in two if r["persona_id"] in URL14]
    s14 = summarize(two14, "N=14 URL검증")

    print("=" * 84)
    print("표 1. 2종 메뉴(003 + 002) 기술통계")
    print("=" * 84)
    print(f"{'구간':<14}{'N':>4}{'P(003)':>9}{'미선택':>9}{'P(002)':>9}{'003부적격':>10}")
    for s in (s28, s14):
        print(f"{s['label']:<14}{s['n']:>4}{s['p003']:>9.1%}{s['none']:>9.1%}{s['p002']:>9.3f}{s['inelig003']:>10}")

    print("\n" + "=" * 84)
    print("표 2. 예약 1건당 기대 매출")
    print("=" * 84)
    print(f"{'구간':<14}{'N':>4}{'E[매출]':>12}{'95% CI':>26}{'폭':>10}")
    for s in (s28, s14):
        print(f"{s['label']:<14}{s['n']:>4}{s['rev']:>12,.0f}   [{s['lo']:,.0f}, {s['hi']:,.0f}]{s['hi']-s['lo']:>10,.0f}")

    print("\n" + "=" * 84)
    print("표 3. 주장별 근거 (2종 메뉴 기준)")
    print("=" * 84)
    claims = []

    lo, hi = s28["lo"], s28["hi"]
    claims.append(("003이 최저가 패키지(480,000) 단독보다 낫다",
                   s28["rev"] - BASELINE_CHEAP,
                   "001 단독 조건 미측정",
                   "검증 불가 (대조군 없음)"))
    claims.append(("003이 아무것도 안 파는 것(0원)보다 매출을 높인다",
                   s28["rev"], f"[{lo:,.0f}, {hi:,.0f}]",
                   "기각" if lo <= 0 else "지지"))
    claims.append(("미선택률이 30% 미만이다",
                   s28["none"], f"점추정 {s28['none']:.1%}",
                   "판정불가 (CI ±%.1f%%)" % (1.96 * math.sqrt(s28["none"] * (1 - s28["none"]) / s28["n"]) * 100)))

    ids = [r["persona_id"] for r in two]
    a = [rev4(by4[i]) for i in ids if i in by4]
    b = [rev2(r) for r in two if r["persona_id"] in by4]
    dlo, dhi = boot_paired(a, b)
    claims.append(("4종 메뉴 → 2종 메뉴로 좁히면 매출이 변한다",
                   sum(a) / len(a) - sum(b) / len(b),
                   f"[{dlo:,.0f}, {dhi:,.0f}]",
                   "구분불가" if dlo <= 0 <= dhi else "유의"))

    pa4 = [by4[i]["p_addon"] or 0 for i in ids if i in by4]
    pa2 = [r["p_addon"] or 0 for r in two if r["persona_id"] in by4]
    plo, phi = boot_paired(pa4, pa2)
    claims.append(("002 확률은 메뉴 구성과 무관하다",
                   sum(pa4) / len(pa4) - sum(pa2) / len(pa2),
                   f"[{plo:.3f}, {phi:.3f}]",
                   "기각" if not (plo <= 0 <= phi) else "지지"))

    for name, est, ci, verdict in claims:
        print(f"\n  주장: {name}")
        print(f"    추정 {est:>+12,.0f}원   CI {ci}")
        print(f"    판정: {verdict}")

    print("\n" + "=" * 84)
    print("표 4. 4종 vs 2종 메뉴 직접 비교 (동일 28명, 대응표본)")
    print("=" * 84)
    print(f"  4종 E[매출] {sum(a)/len(a):>12,.0f}원   (자격 근거 없는 001·LUX 포함 → 오염)")
    print(f"  2종 E[매출] {sum(b)/len(b):>12,.0f}원   (자격 요건 없음 → 깨끗)")
    print(f"  차이        {sum(a)/len(a)-sum(b)/len(b):>+12,.0f}원   95%CI [{dlo:,.0f}, {dhi:,.0f}]")

    print("\n" + "=" * 84)
    print("표 5. 표본 정밀도 한계")
    print("=" * 84)
    for label, p, n in (("P(003) N=28", s28["p003"], 28), ("P(003) N=14", s14["p003"], 14)):
        se = math.sqrt(p * (1 - p) / n)
        print(f"  {label:<14} {p:>6.1%}  SE={se:.3f}  95%CI ±{1.96*se:.1%}")
    print(f"\n  의미승인 페르소나: 0명 → 모든 수치는 '기술통계'이며 모집단 추론 아님")


if __name__ == "__main__":
    main()
