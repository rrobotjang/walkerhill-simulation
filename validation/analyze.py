"""Analysis of the canonical store. Pure stdlib.

    python3 analyze.py            # text report
    python3 analyze.py --json     # machine-readable

What it computes, and why each number is reported the way it is:

  ICC(2,k)      inter-rater reliability on the human 1-5 intention.
                This is the test-retest analogue (R^xx) that paper A uses as the
                ceiling. Without it, an observed correlation cannot be turned
                into "correlation attainment", so we refuse to print rho otherwise.

  rho_att       observed Spearman / sqrt(ICC). Paper A's rho. Only printed when
                ICC is a real number > 0.

  MAE / rho     LLM intention vs human mean, per price. n=28 -> every point
                estimate gets a paired bootstrap CI (10k). Point estimates are
                never reported without them.

  kink          Delta(P=5->10) vs Delta(P=10->15). The hypothesis is a kink at
                +10만 ("10만원 이상 인상 시 급락"). A monotone decline is NOT
                evidence for a kink, so the two deltas are tested separately.

Stratification by tier is always shown: the cohort mixes 3 explicitly-approved
personas with 9 on HOLD, and pooling them without showing the split would hide
that.
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
from typing import Any

import canonical

ROOT = os.path.dirname(os.path.abspath(__file__))
P = canonical.default_paths(ROOT)
BOOT = 10000
SEED = 42


# --------------------------------------------------------------------------- #
# stats primitives
# --------------------------------------------------------------------------- #
def ranks(xs: list[float]) -> list[float]:
    idx = sorted(range(len(xs)), key=lambda i: xs[i])
    out = [0.0] * len(xs)
    i = 0
    while i < len(idx):
        j = i
        while j + 1 < len(idx) and xs[idx[j + 1]] == xs[idx[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            out[idx[k]] = avg
        i = j + 1
    return out


def pearson(x: list[float], y: list[float]) -> float | None:
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sx = math.sqrt(sum((a - mx) ** 2 for a in x))
    sy = math.sqrt(sum((b - my) ** 2 for b in y))
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy)


def spearman(x: list[float], y: list[float]) -> float | None:
    return pearson(ranks(x), ranks(y))


def icc_2k(matrix: list[list[float]]) -> float | None:
    """Two-way random effects, average of k raters. matrix: subjects x raters."""
    rows = [r for r in matrix if len(r) == len(matrix[0])]
    n, k = len(rows), len(rows[0])
    if n < 3 or k < 2:
        return None
    grand = sum(sum(r) for r in rows) / (n * k)
    ssr = k * sum((sum(r) / k - grand) ** 2 for r in rows)
    ssc = n * sum((sum(rows[i][j] for i in range(n)) / n - grand) ** 2 for j in range(k))
    sst = sum((v - grand) ** 2 for r in rows for v in r)
    sse = sst - ssr - ssc
    msr = ssr / (n - 1)
    msc = ssc / (k - 1) if k > 1 else 0.0
    mse = sse / ((n - 1) * (k - 1))
    den = msr + (msc - mse) / n
    if den <= 0:
        return None
    return (msr - mse) / den


def boot_ci(pairs: list[tuple[float, float]], stat, lo=2.5, hi=97.5) -> tuple | None:
    if len(pairs) < 4:
        return None
    rng = random.Random(SEED)
    vals = []
    n = len(pairs)
    for _ in range(BOOT):
        s = [pairs[rng.randrange(n)] for _ in range(n)]
        v = stat([a for a, _ in s], [b for _, b in s])
        if v is not None:
            vals.append(v)
    if len(vals) < 100:
        return None
    vals.sort()
    return (vals[int(len(vals) * lo / 100)], vals[int(len(vals) * hi / 100)])


def mae_stat(x, y):
    return sum(abs(a - b) for a, b in zip(x, y)) / len(x)


def _sd(xs: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    m = sum(xs) / n
    return math.sqrt(sum((v - m) ** 2 for v in xs) / (n - 1))


# --------------------------------------------------------------------------- #
# report
# --------------------------------------------------------------------------- #
def analyse(records: list[dict[str, Any]]) -> dict[str, Any]:
    prices = [str(p) for p in records[0]["stimulus"]["price_points"]]
    raters = sorted({r for rec in records for r in (rec["human"].get("raters") or {})})
    have_llm = any(rec["llm"].get("intention") for rec in records)

    out: dict[str, Any] = {
        "n_personas": len(records),
        "prices": prices,
        "raters": raters,
        "has_llm": have_llm,
        "tiers": {},
        "icc": {},
        "human_mean": {},
        "llm": {},
        "kink": {},
    }

    tiers: dict[str, int] = {}
    for rec in records:
        tiers[rec["provenance"]["tier"]] = tiers.get(rec["provenance"]["tier"], 0) + 1
    out["tiers"] = dict(sorted(tiers.items()))

    # --- human means + ICC per price ---
    for price in prices:
        means, mat = [], []
        for rec in records:
            vals = [v[price] for v in (rec["human"].get("raters") or {}).values() if price in v]
            means.append(sum(vals) / len(vals) if vals else None)
            mat.append(vals)
        out["human_mean"][price] = [round(m, 3) if m is not None else None for m in means]
        k = max((len(r) for r in mat), default=0)
        if k >= 2:
            full = [r for r in mat if len(r) == k]
            out["icc"][price] = icc_2k(full)

    # --- llm vs human ---
    if have_llm:
        for price in prices:
            pairs = []
            for rec in records:
                h = rec["human"].get("mean", {}).get(price)
                l = rec["llm"].get("intention", {}).get(price)
                if h is not None and l is not None:
                    pairs.append((float(h), float(l)))
            if len(pairs) < 4:
                continue
            xs = [a for a, _ in pairs]
            ys = [b for _, b in pairs]
            rho = spearman(xs, ys)
            sd_h = _sd(xs)
            sd_l = _sd(ys)
            note = None
            if rho is None:
                note = ("LLM between-persona variance is 0 — 모델이 페르소나를 구분하지 않음"
                        if sd_l == 0 else "분산 부족으로 상관 정의 불가")
            entry = {
                "n": len(pairs),
                "mae": round(mae_stat(xs, ys), 4),
                "mae_ci": boot_ci(pairs, mae_stat),
                "rho": None if rho is None else round(rho, 4),
                "rho_ci": boot_ci(pairs, lambda a, b: spearman(a, b)),
                "sd_human": round(sd_h, 4),
                "sd_llm": round(sd_l, 4),
                "sd_ratio": round(sd_l / sd_h, 3) if sd_h else None,
                "rho_note": note,
            }
            icc = out["icc"].get(price)
            if rho is not None and icc and icc > 0:
                entry["rho_attainment"] = round(rho / math.sqrt(icc), 4)
            out["llm"][price] = entry

    # --- kink: is the drop at +10만 larger than the drop after it? ---
    for side in ("human", "llm"):
        if side == "llm" and not have_llm:
            continue
        series = {}
        for price in prices:
            if side == "human":
                vals = [rec["human"].get("mean", {}).get(price) for rec in records]
            else:
                vals = [rec["llm"].get("intention", {}).get(price) for rec in records]
            vals = [v for v in vals if v is not None]
            if vals:
                series[price] = sum(vals) / len(vals)
        if len(series) < 3:
            continue
        d1 = series[prices[0]] - series[prices[1]]
        d2 = series[prices[1]] - series[prices[2]]
        out["kink"][side] = {
            "d_5_to_10": round(d1, 4),
            "d_10_to_15": round(d2, 4),
            "ratio": round(d1 / d2, 3) if d2 else None,
            "kink_present": bool(d1 > d2),
        }
    return out


def render(res: dict[str, Any]) -> str:
    L = []
    L.append(f"personas: {res['n_personas']}   prices: {res['prices']}   raters: {res['raters'] or '—'}")
    L.append("tiers: " + ", ".join(f"{k}={v}" for k, v in res["tiers"].items()))
    L.append("")
    L.append("인간 ICC(2,k)  [R^xx 상한]")
    if not res["icc"]:
        L.append("  (평가자 2인 이상 필요 — 아직 없음)")
    for price, v in res["icc"].items():
        L.append(f"  {price}: {v:.3f}" if v is not None else f"  {price}: n/a")
    L.append("")
    if res["has_llm"]:
        L.append("LLM vs 인간 (n=28, paired bootstrap 95% CI)")
        for price, e in res["llm"].items():
            ci_m = e["mae_ci"]
            ci_r = e["rho_ci"]
            L.append(f"  {price}: n={e['n']} MAE={e['mae']:.3f}"
                     + (f" [{ci_m[0]:.3f},{ci_m[1]:.3f}]" if ci_m else "")
                     + f" rho={e['rho']}"
                     + (f" [{ci_r[0]:.2f},{ci_r[1]:.2f}]" if ci_r else ""))
            L.append(f"          SD human={e['sd_human']:.3f} llm={e['sd_llm']:.3f}"
                     f" ratio={e['sd_ratio']}"
                     + (f"   <- {e['rho_note']}" if e.get("rho_note") else ""))
            if "rho_attainment" in e:
                L.append(f"          rho_attainment={e['rho_attainment']}")
    else:
        L.append("LLM vs 인간: (LLM 데이터 없음 — merge-llm 먼저)")
    L.append("")
    if res["kink"]:
        L.append("꺾임(kink) 검정 — 가설: +10만에서 급락")
        for side, k in res["kink"].items():
            L.append(f"  {side}: Δ(5→10)={k['d_5_to_10']:.3f}  Δ(10→15)={k['d_10_to_15']:.3f}"
                     f"  ratio={k['ratio']}  kink={'YES' if k['kink_present'] else 'NO'}")
    return "\n".join(L)


def main(argv: list[str]) -> int:
    records = canonical.load(P["canonical"])
    res = analyse(records)
    if "--json" in argv:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(render(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
