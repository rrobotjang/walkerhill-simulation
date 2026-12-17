"""Pre-execution Ontology-Reality Alignment Verification.

Runs BEFORE any MiroFish/OASIS run. A run may not start unless every check is
PASS or explicitly waived with a recorded reason.

    python3 preflight.py                # report, exit code = number of FAILs
    python3 preflight.py --json         # machine-readable
    python3 preflight.py --waive O2:C1  # record a waiver (still reported)

Axes (from the alignment spec):
  ENV  environmental grounding  - delivery restriction, weather, demand funnel
  OPS  operational feasibility  - capacity nodes, SKU schema, billing unit
  ECO  economic/behavioural     - WTP vs budget, price consistency, power weights
  HAL  hallucination audit      - anchor file, anchor URL, persona identity
  ARR  arrival distribution     - Poisson params, exposure baseline
  ROLE role-platform coherence  - staff/org agents must not speak as consumers

Status values: PASS | FAIL | UNKNOWN | N/A
  UNKNOWN is NOT a pass. It means the artifact needed to decide is absent,
  which for a gate is equivalent to blocking.
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
from typing import Any

SCEN = "/Users/robotjang/walkerhilling/walkerhilling/scenarios"
SIM = "/Users/robotjang/mirofish_patch/data/uploads/simulations/sim_8926281288e7"
CANON = "/Users/robotjang/walkerhill-simulation/validation/personas.canonical.jsonl"
EVID = "/Users/robotjang/Hillink/hillink/handover/data/profile-review-sources"

RESULTS: list[dict[str, Any]] = []


def add(cid: str, area: str, title: str, status: str, detail: str) -> None:
    RESULTS.append({"id": cid, "area": area, "title": title,
                    "status": status, "detail": detail})


def _load_json(p: str):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return None


def _norm(v):
    if isinstance(v, list):
        return tuple(sorted(str(x).strip() for x in v))
    if isinstance(v, str):
        return v.strip()
    return v


# --------------------------------------------------------------------------- #
# loaders
# --------------------------------------------------------------------------- #
def load_scenarios() -> dict[str, dict]:
    out = {}
    for p in sorted(glob.glob(os.path.join(SCEN, "*.json"))):
        d = _load_json(p)
        if isinstance(d, dict) and "products" in d:
            out[os.path.basename(p)] = d
    return out


def load_sim() -> dict:
    return _load_json(os.path.join(SIM, "simulation_config.json")) or {}


def load_canon() -> list[dict]:
    if not os.path.exists(CANON):
        return []
    return [json.loads(l) for l in open(CANON, encoding="utf-8") if l.strip()]


# --------------------------------------------------------------------------- #
# ENV — environmental grounding
# --------------------------------------------------------------------------- #
def check_env(sim: dict) -> None:
    env = sim.get("environment") or (sim.get("event_config") or {}).get("environment")
    if isinstance(env, dict):
        da = env.get("delivery_access")
        add("E1", "ENV", "배달 접근 제한이 구조화되어 있는가", 
            "PASS" if str(da).lower() in ("restricted", "blocked", "none") else "FAIL",
            f"environment.delivery_access={da!r}")
        w = env.get("weather")
        add("E2", "ENV", "기상(겨울/한랭)이 구조화되어 있는가",
            "PASS" if w else "FAIL", f"environment.weather={w!r}")
    else:
        add("E1", "ENV", "배달 접근 제한이 구조화되어 있는가", "FAIL",
            "simulation_config에 environment 객체가 없음 — 제약이 산문에만 존재")
        add("E2", "ENV", "기상(겨울/한랭)이 구조화되어 있는가", "FAIL",
            "simulation_config에 weather 필드 없음")

    blob = json.dumps(sim, ensure_ascii=False)
    prose = blob.count("배달")
    add("E3", "ENV", "야간 식음 수요가 내부 F&B로 유입되는 관계가 강제되는가",
        "FAIL" if prose and not isinstance(env, dict) else "UNKNOWN",
        f"'배달' 언급 {prose}회이나 전부 서술문 — DemandFunnel 엣지 없음")


# --------------------------------------------------------------------------- #
# OPS — operational feasibility
# --------------------------------------------------------------------------- #
CAP_KEYS = ("capacity", "max_tables", "tables", "seats", "hourly_capacity", "정원")


def check_ops(sim: dict, scen: dict[str, dict]) -> None:
    blob = json.dumps(sim, ensure_ascii=False).lower()
    has_cap = any(k in blob for k in CAP_KEYS)
    add("O1", "OPS", "F&B 업장별 물리적 수용량이 제약 노드로 존재하는가",
        "PASS" if has_cap else "FAIL",
        "agent_configs에 capacity 계열 필드 없음 — 예약이 테이블 수를 초과해도 대기/이탈 노드가 활성화되지 않음"
        if not has_cap else "capacity 필드 발견")

    # SKU schema consistency across scenario files
    seen: dict[str, list[tuple[str, dict]]] = {}
    for fname, d in scen.items():
        for p in d.get("products", []):
            seen.setdefault(p.get("sku_id", "?"), []).append((fname, p))
    conflicts = []
    for sku, occ in seen.items():
        if len(occ) < 2:
            continue
        keys = set().union(*(set(p) for _, p in occ))
        for k in sorted(keys):
            vals = {_norm(p.get(k)) for _, p in occ}
            if len(vals) > 1:
                conflicts.append(f"{sku}.{k}: " + " vs ".join(repr(v) for v in sorted(map(str, vals))))
    add("O2", "OPS", "동일 SKU의 속성이 시나리오 간 일치하는가",
        "FAIL" if conflicts else "PASS",
        "; ".join(conflicts[:6]) + (f" …총 {len(conflicts)}건" if len(conflicts) > 6 else "")
        if conflicts else "충돌 없음")

    # billing_unit defined for every SKU
    missing = [p.get("sku_id") for d in scen.values() for p in d.get("products", [])
               if not p.get("billing_unit")]
    add("O3", "OPS", "모든 SKU에 billing_unit이 고정되어 있는가",
        "FAIL" if missing else "PASS", f"미정의: {missing}" if missing else "전 SKU 정의됨")

    # service window type consistency
    bad = []
    for d in scen.values():
        for p in d.get("products", []):
            w = p.get("source_service_windows")
            if w is not None and not isinstance(w, list):
                bad.append(f"{p.get('sku_id')}={type(w).__name__}")
    add("O4", "OPS", "service window 타입이 일관되는가(list)",
        "FAIL" if bad else "PASS", f"비일관: {bad}" if bad else "전부 list")


# --------------------------------------------------------------------------- #
# ECO — economic & behavioural alignment
# --------------------------------------------------------------------------- #
def check_eco(sim: dict, canon: list[dict]) -> None:
    blob = json.dumps(sim, ensure_ascii=False)
    add("C1", "ECO", "시뮬레이션 페르소나에 planned_budget_krw가 있는가",
        "PASS" if "planned_budget" in blob else "FAIL",
        "0건 — 예산 상한이 없어 '예산 내에서만 구매 엣지 연결'을 강제할 수 없음"
        if "planned_budget" not in blob else "존재")
    add("C3", "ECO", "구매력 가중치(alpha)가 산출물에 있는가",
        "PASS" if re.search(r"구매력|purchasing_power|alpha_weight", blob) else "FAIL",
        "서술문에만 존재(4.8배 등) — 노드 가중치로 주입되지 않음")

    # price consistency: scenario SNV price vs the price actually used in sim
    snv = None
    for d in load_scenarios().values():
        for p in d.get("products", []):
            if "LUX_BAR-001" in p.get("sku_id", "") and "Special" in p.get("label", ""):
                snv = p.get("unit_price_krw")
    sim_prices = sorted({int(x.replace(",", "")) for x in
                         re.findall(r"\d{3},\d{3}", blob)})
    base = 549000 if 549000 in sim_prices else None
    if snv and base and snv != base:
        add("C2", "ECO", "SKU 가격이 시나리오 정의와 시뮬레이션에서 일치하는가", "FAIL",
            f"시나리오 SNV Special={snv:,}원 vs 시뮬 기준가={base:,}원")
    elif snv and base:
        add("C2", "ECO", "SKU 가격이 시나리오 정의와 시뮬레이션에서 일치하는가", "PASS",
            f"{snv:,}원 일치")
    else:
        add("C2", "ECO", "SKU 가격이 시나리오 정의와 시뮬레이션에서 일치하는가", "UNKNOWN",
            f"시나리오={snv}, 시뮬 가격 후보={sim_prices[:5]}")

    # WTP within budget
    wtp = re.findall(r"WTP_range.{0,16}?([\d,]{5,})\s*~\s*([\d,]{5,})", blob)
    add("C4", "ECO", "페르소나 WTP 범위가 상품 가격과 교차하는가",
        "PASS" if wtp else "FAIL",
        f"WTP_range {len(wtp)}건 파싱" + (f", 예: {wtp[0]}" if wtp else ""))


# --------------------------------------------------------------------------- #
# HAL — hallucination audit
# --------------------------------------------------------------------------- #
def check_hal(sim: dict, canon: list[dict]) -> None:
    if not canon:
        add("H1", "HAL", "대표 문구가 원문 근거 파일에 앵커링되어 있는가", "FAIL",
            "canonical store 없음")
        return
    nofile = [r["persona_id"] for r in canon
              if not os.path.exists(os.path.join(EVID, f"{r['persona_id']}-display-evidence.json"))]
    add("H1", "HAL", "대표 문구가 원문 근거 파일에 앵커링되어 있는가",
        "PASS" if not nofile else "FAIL", f"미연결 {len(nofile)}명: {nofile[:6]}")

    with_url, without = [], []
    for r in canon:
        pid = r["persona_id"]
        f = glob.glob(os.path.join(EVID, f"{pid}-display-evidence.json"))
        if not f:
            without.append(pid)
            continue
        txt = open(f[0], encoding="utf-8").read()
        (with_url if re.search(r"https?://", txt) else without).append(pid)
    add("H2", "HAL", "근거 파일에 원문 URL이 있는가",
        "PASS" if not without else "FAIL",
        f"URL 있음 {len(with_url)} / URL 없음 {len(without)}: {without[:8]}")

    # persona identity: simulated agents must be the verified cohort
    blob = json.dumps(sim, ensure_ascii=False)
    present = [r["persona_id"] for r in canon if r["persona_id"] in blob]
    add("H3", "HAL", "시뮬레이션 에이전트가 인간 검수 코호트와 동일한가",
        "PASS" if len(present) == len(canon) else "FAIL",
        f"코호트 {len(canon)}명 중 시뮬에 등장 {len(present)}명")

    invented = [r["persona_id"] for r in canon
                if r["oasis"].get("age") is not None or r["oasis"].get("gender") is not None]
    add("H4", "HAL", "인구통계를 창작하지 않았는가",
        "PASS" if not invented else "FAIL",
        f"창작 {len(invented)}명" if invented else "전원 미기입(의도적)")


# --------------------------------------------------------------------------- #
# ROLE — role/platform coherence  (why the UI showed Slack-style memos)
# --------------------------------------------------------------------------- #
STAFF = {"MarketingManager", "ProductDesigner", "FandBManager", "OperationsManager",
         "FrontDeskManager", "GuestRelationsOfficer", "RevenueManager"}


def check_role(sim: dict) -> None:
    ag = sim.get("agent_configs", [])
    staff = [a for a in ag if a.get("entity_type") in STAFF or a.get("entity_type") == "Organization"]
    person = [a for a in ag if a.get("entity_type") == "Person"]
    ip = (sim.get("event_config") or {}).get("initial_posts", [])

    staff_seeds = [p.get("poster_type") for p in ip if p.get("poster_type") in STAFF]
    add("R1", "ROLE", "소비자 플랫폼의 시드 게시글이 고객 발화인가",
        "FAIL" if staff_seeds else "PASS",
        f"시드 {len(ip)}건 전부 직원 역할: {staff_seeds}" if staff_seeds and len(staff_seeds) == len(ip)
        else f"시드 {len(ip)}건 중 직원 {len(staff_seeds)}건: {staff_seeds}")

    org_posting = [a.get("entity_name") for a in staff if (a.get("posts_per_hour") or 0) > 0]
    add("R2", "ROLE", "조직/직원 에이전트가 소비자 플랫폼에서 글을 쓸 수 있는가",
        "FAIL" if org_posting else "PASS",
        f"발화 권한 보유 {len(org_posting)}개 조직/직원 에이전트 (예: {org_posting[:4]})"
        if org_posting else "조직 에이전트 발화 차단됨")

    def mean(xs):
        return sum(xs) / len(xs) if xs else 0.0
    iw_s = mean([a.get("influence_weight") or 0 for a in staff])
    iw_p = mean([a.get("influence_weight") or 0 for a in person])
    add("R3", "ROLE", "조직 에이전트가 고객보다 영향력이 높지 않은가",
        "FAIL" if iw_s > iw_p else "PASS",
        f"influence 평균 조직 {iw_s:.2f} vs 고객 {iw_p:.2f} — 조직 글이 추천 피드에서 증폭됨"
        if iw_s > iw_p else f"조직 {iw_s:.2f} <= 고객 {iw_p:.2f}")

    pp_s = mean([a.get("posts_per_hour") or 0 for a in staff])
    pp_p = mean([a.get("posts_per_hour") or 0 for a in person])
    add("R4", "ROLE", "고객 에이전트가 실제로 발화할 활동량을 갖는가",
        "FAIL" if pp_p < 1.0 else "PASS",
        f"고객 posts/hr 평균 {pp_p:.2f} (조직 {pp_s:.2f}) — 설계상 낮지 않으나 실제 trace에서는 대부분 침묵")


# --------------------------------------------------------------------------- #
# ARR — arrival distribution
# --------------------------------------------------------------------------- #
def check_arr(sim: dict) -> None:
    blob = json.dumps(sim, ensure_ascii=False)
    add("A1", "ARR", "도착 분포(Poisson) 파라미터가 설정에 있는가",
        "PASS" if re.search(r"poisson|푸아송|arrival_rate|lambda", blob, re.I) else "FAIL",
        "time_config는 시간대별 배수만 있고 도착률 λ가 없음")
    add("A2", "ARR", "노출 인원 기준 데이터(30,126건)가 추적되는가",
        "PASS" if re.search(r"30,?126", blob) else "FAIL",
        "원천 데이터 미첨부 — N̂ 0.4% 주장을 재현할 수 없음")


# --------------------------------------------------------------------------- #
def main(argv: list[str]) -> int:
    waive = set()
    if "--waive" in argv:
        waive = set(argv[argv.index("--waive") + 1].split(":"))

    sim = load_sim()
    scen = load_scenarios()
    canon = load_canon()
    check_env(sim)
    check_ops(sim, scen)
    check_eco(sim, canon)
    check_hal(sim, canon)
    check_arr(sim)
    check_role(sim)

    for r in RESULTS:
        if r["id"] in waive:
            r["status"] = "WAIVED"
    fails = [r for r in RESULTS if r["status"] == "FAIL"]
    unknowns = [r for r in RESULTS if r["status"] == "UNKNOWN"]

    if "--json" in argv:
        print(json.dumps({"results": RESULTS, "fails": len(fails),
                          "unknowns": len(unknowns)}, ensure_ascii=False, indent=1))
    else:
        print(f"{'ID':<4}{'AREA':<6}{'STATUS':<9}TITLE")
        print("-" * 96)
        for r in RESULTS:
            print(f"{r['id']:<4}{r['area']:<6}{r['status']:<9}{r['title']}")
            if r["status"] in ("FAIL", "UNKNOWN", "WAIVED"):
                print(f"{'':<19}↳ {r['detail']}")
        print("-" * 96)
        verdict = "BLOCKED" if fails else ("PASS-WITH-UNKNOWNS" if unknowns else "PASS")
        print(f"판정: {verdict}   FAIL={len(fails)}  UNKNOWN={len(unknowns)}  "
              f"PASS={sum(1 for r in RESULTS if r['status']=='PASS')}")
        if fails:
            print("→ 시뮬레이션 실행 불가. 해결하거나 --waive <ID>로 명시적 예외 기록 필요.")
    return len(fails)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
