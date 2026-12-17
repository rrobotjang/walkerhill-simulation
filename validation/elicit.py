import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.abspath(__file__))
CANON = os.path.join(ROOT, "personas.canonical.jsonl")
SCEN_DIR = "/Users/robotjang/walkerhilling/walkerhilling/scenarios"
ENV_LIST = "/Users/robotjang/mirofish_patch/env.list"
SCENARIO_ID = "S01_revenue_max_winter"
MOMENT = "2026-12-24(목) 19:00, 1박"

ROOM_UNIT = "ROOM"
ORDER_UNIT = "ORDER"


def load_env(path):
    env = {}
    if not os.path.exists(path):
        return env
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def load_catalog(scenario_id):
    for p in sorted(os.listdir(SCEN_DIR)):
        if not p.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(SCEN_DIR, p), encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if d.get("scenario_id") == scenario_id:
            return d
    raise SystemExit(f"scenario {scenario_id} not found")


def load_personas(limit=None):
    rows = [json.loads(l) for l in open(CANON, encoding="utf-8") if l.strip()]
    rows = [r for r in rows if r["provenance"]["runnable"]]
    return rows[:limit] if limit else rows


def build_prompt(persona, catalog):
    prods = catalog["products"]
    lines = []
    for p in prods:
        unit = "객실 1건당 1회" if p["billing_unit"] == ROOM_UNIT else "주문 1건당 1회"
        lines.append(
            f"- {p['sku_id']} / {p['label']} / {p['unit_price_krw']:,}원 / {unit}\n"
            f"  포함: {', '.join(p['included_components'])} / 조건: {p['eligibility_condition']}"
        )
    room = [p["sku_id"] for p in prods if p["billing_unit"] == ROOM_UNIT]
    order = [p["sku_id"] for p in prods if p["billing_unit"] == ORDER_UNIT]

    return f"""당신은 아래 실제 고객 한 명입니다. 다른 사람이 아니라 이 고객의 입장에서만 판단하십시오.

[고객]
{persona['oasis']['user_char']}

[상황]
시점: {MOMENT} / 장소: 워커힐 / 인원·일정은 고객 정보에 따름.

[선택지]
{chr(10).join(lines)}

[규칙]
1. 객실 단위 상품({', '.join(room)})은 객실 1개에 하나만 고를 수 있습니다.
2. 주문 단위 상품({', '.join(order)})은 객실 선택과 무관하게 추가로 구매할 수 있습니다.
3. 조건에 맞지 않아 살 수 없으면 eligible=false, p_buy=0.00 으로 두십시오. 이때 0.00은 "살 수 없음"이며 "안 산다"와 구분됩니다.
4. 조건에 맞는 상품은 0.01~1.00 사이로 답하십시오. 0.00은 자격이 없을 때만 씁니다.
5. 가격은 협상 불가입니다. 예산에 맞지 않으면 낮은 확률을 주십시오.

[출력] 아래 JSON만 출력하십시오. 설명·마크다운 없이 JSON 객체 하나만.
{{
  "eligible": {{"SKU_ID": true}},
  "p_buy": {{"SKU_ID": 0.00}},
  "chosen_package": "SKU_ID 또는 none",
  "p_addon": 0.00,
  "reason": {{"SKU_ID": "이 고객이 그렇게 판단하는 이유 한 문장"}},
  "budget_krw": null
}}"""


def call_llm(base, key, model, prompt, timeout=120, max_tokens=3000):
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": "당신은 실제 소비자 역할을 하는 응답자입니다. 반드시 JSON 객체 하나만 출력합니다."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.7,
        "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    choice = d["choices"][0]
    msg = choice.get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    if not content:
        content = msg.get("reasoning") or ""
    if not content:
        raise KeyError(f"empty content (finish_reason={choice.get('finish_reason')})")
    return content


def extract_json(text):
    if not isinstance(text, str):
        text = str(text or "")
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text, m.start())
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "p_buy" in obj:
            return obj
    return None


def normalize(obj, catalog):
    ids = [p["sku_id"] for p in catalog["products"]]
    by_canon = {re.sub(r"[^A-Z0-9]", "", i.upper()): i for i in ids}

    def remap(d):
        out = {}
        for k, v in (d or {}).items():
            ck = re.sub(r"[^A-Z0-9]", "", str(k).upper())
            if ck in by_canon:
                out[by_canon[ck]] = v
        return out

    eligible = remap(obj.get("eligible"))
    pbuy = remap(obj.get("p_buy"))
    reason = remap(obj.get("reason"))

    scores = {}
    for i in ids:
        e = bool(eligible.get(i, False))
        try:
            p = float(pbuy.get(i, 0.0))
        except (TypeError, ValueError):
            p = 0.0
        p = 0.0 if not e else min(max(p, 0.01), 1.0)
        scores[i] = {"eligible": e, "p_buy": p, "reason": str(reason.get(i, ""))}

    chosen = obj.get("chosen_package")
    ck = re.sub(r"[^A-Z0-9]", "", str(chosen).upper()) if chosen else ""
    chosen = by_canon.get(ck, "none")
    try:
        addon = float(obj.get("p_addon", 0.0))
    except (TypeError, ValueError):
        addon = 0.0
    return scores, chosen, min(max(addon, 0.0), 1.0)


def elicit_one(persona, catalog, cfg):
    prompt = build_prompt(persona, catalog)
    last_err = None
    for attempt in range(3):
        try:
            text = call_llm(cfg["base"], cfg["key"], cfg["model"], prompt,
                            max_tokens=1500 * (attempt + 1))
            obj = extract_json(text)
            if obj is None:
                last_err = f"unparseable: {text[:200]}"
                continue
            scores, chosen, addon = normalize(obj, catalog)
            return {
                "persona_id": persona["persona_id"],
                "scenario_id": catalog["scenario_id"],
                "moment": MOMENT,
                "scores": scores,
                "chosen_package": chosen,
                "p_addon": addon,
                "budget_krw": obj.get("budget_krw"),
                "raw_response": text,
                "attempts": attempt + 1,
                "error": None,
            }
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError) as e:
            last_err = f"{type(e).__name__}: {e}"
    return {
        "persona_id": persona["persona_id"],
        "scenario_id": catalog["scenario_id"],
        "moment": MOMENT,
        "scores": {},
        "chosen_package": None,
        "p_addon": None,
        "budget_krw": None,
        "raw_response": None,
        "attempts": 3,
        "error": last_err,
    }


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=os.path.join(ROOT, "elicitation.jsonl"))
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--skus", default=None)
    a = ap.parse_args(argv)

    env = load_env(ENV_LIST)
    cfg = {
        "base": env.get("LLM_BASE_URL", "https://ainize.ai/v1"),
        "key": env.get("LLM_API_KEY") or env.get("OPENAI_API_KEY", ""),
        "model": env.get("LLM_MODEL_NAME", "Qwen3.8-Flash-Next"),
    }
    if not cfg["key"]:
        print("missing LLM_API_KEY", file=sys.stderr)
        return 2

    catalog = load_catalog(SCENARIO_ID)
    if a.skus:
        keep = set(a.skus.split(","))
        catalog["products"] = [p for p in catalog["products"] if p["sku_id"] in keep]
    personas = load_personas(a.limit)

    prior = {}
    if a.resume and os.path.exists(a.out):
        for line in open(a.out, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                prior[r["persona_id"]] = r
        done = {pid for pid, r in prior.items() if r.get("error") is None}
        personas = [p for p in personas if p["persona_id"] not in done]
        print(f"resume: {len(done)} already ok, retrying {len(personas)}")

    print(f"scenario={SCENARIO_ID} personas={len(personas)} model={cfg['model']}")

    results = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(elicit_one, p, catalog, cfg): p["persona_id"] for p in personas}
        for f in as_completed(futs):
            r = f.result()
            results.append(r)
            status = "ok" if r["error"] is None else f"ERR {r['error'][:60]}"
            print(f"  {r['persona_id']:<12} {status}")

    fresh = {r["persona_id"]: r for r in results}
    merged = {**prior, **fresh}
    results = list(merged.values())

    results.sort(key=lambda r: r["persona_id"])
    with open(a.out, "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    ok = sum(1 for r in results if r["error"] is None)
    print(f"\nok {ok}/{len(results)} -> {a.out}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
