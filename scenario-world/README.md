# Scenario World

Persona-grounded scenario simulation layer over HILLINK.

This service does not reimplement the HILLINK visit engine. It:

1. loads approved HILLINK personas,
2. builds a persona → type → ontology → product graph,
3. converts a scenario prompt into the HILLINK `/api/visit` contract,
4. calls HILLINK in `rules` mode,
5. generates a fast operator report from the returned visit result.

## What is runnable now

- First product surface: `SANTA_KIDS_VILLAGE_2026` + 2026 Christmas room packages.
- Personas: only `demo_display` personas are selectable, up to all 11 approved personas per simulation (same as autonomy). The default set is `A02`, `A04`, `A05`. Display labels mirror HILLINK's `display_registry.js` (`p_id` when issued, otherwise `No.####` from its `no`); raw IDs such as `A02` remain the internal and HILLINK engine identifier.
- Judgment: `rules` by default, or `llm_pilot` for the local ReAct action-loop pilot (up to four sequential model turns per persona). The pilot requires `SCENARIO_REPORT_LLM=1` and a configured LLM API key; HILLINK LIVE LLM remains gated by its own approval, budget, and credential contract.
- Autonomy: `POST /v1/autonomy` uses HILLINK rules by default. Set `engine` to `llm_react` to run a local graph-grounded ReAct day plan for up to 11 approved personas; intervention and before/after comparison are retained. LLM-generated spend is an estimate, and this mode does not execute HILLINK. When the report LLM is enabled, the response also estimates menu units from each persona's logged venue visits and, for comparisons, estimates the no-intervention baseline separately.
- Report: deterministic fallback by default. Set `SCENARIO_REPORT_LLM=1` plus an OpenAI-compatible endpoint and model chain to use the report LLM. The configured models are tried in order.
- Menu volume: when the LLM is enabled, a constrained JSON estimate selects menu units only for F&B venues present in the returned visit scenes or autonomy action logs. The local menu snapshot has 152 source-hash-matched items from seven handover PDFs; The Buffet and Re:Bar are not forecast until their menu sources are available. Results are persona-based estimates, not POS data or calibrated sales forecasts. Menu prices and current availability are not verified, and no revenue is calculated. Autonomy baselines are estimated independently; displayed SKU differences are estimated quantity changes, not actual sales deltas.
- Interpretation: `POST /v1/simulations/{id}/interpretation` adds a separate interpretation layer. It can translate the persona ontology to plain English labels and falls back deterministically if the LLM is unavailable.

## Run

```bash
cd /Users/robotjang/walkerhill-simulation/scenario-world
uv sync
uv run uvicorn scenario_world.main:app --host 127.0.0.1 --port 8770
```

HILLINK must be running on `http://127.0.0.1:8994` for live calls. The HILLINK start script requires Python 3.11:

```bash
cd /Users/robotjang/Hillink
HILLINK_PYTHON=/opt/homebrew/bin/python3.11 bash hillink/tools/start_product.sh
```

If HILLINK is not running, the API still starts and graph/persona endpoints work; simulations return a failed record rather than pretending to have run.

## API

- `GET /health`
- `GET /v1/personas?approved_only=true`
- `GET /v1/products`
- `GET /v1/graph`
- `GET /v1/graph/personas/A02`
- `GET /v1/autonomy/meta`
- `POST /v1/autonomy`
- `POST /v1/simulations`
- `GET /v1/simulations/{id}`
- `POST /v1/simulations/{id}/interpretation`

Example:

```bash
curl -s http://127.0.0.1:8770/v1/simulations \
  -H 'content-type: application/json' \
  -d '{
    "name": "2026 Christmas family test",
    "prompt": "2대 1소 가족이 산타빌리지 3부와 조식을 어떻게 소비하는지 보고 싶다.",
    "persona_ids": ["A02"],
    "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
    "start_date": "2026-12-18",
    "include_ledger": true
  }'
```

Autonomy can use either HILLINK rules or Scenario World LLM ReAct:

```bash
curl -s http://127.0.0.1:8770/v1/autonomy \
  -H 'content-type: application/json' \
  -d '{
    "persona_ids": ["A02", "A04"],
    "mode": "many",
    "engine": "llm_react",
    "prompt": "Simulate an independent hotel day using only persona and graph facts.",
    "intervention": "pizzahill_full",
    "compare": true,
    "seed": 0
  }'
```

The ReAct response preserves the autonomy persona/log/compare structure. Its `engine.execution_mode` explicitly identifies that it is an LLM simulation, not HILLINK execution.

Recorded JSON event streams can be replayed and checked without making new LLM calls:

```bash
uv run python -m scenario_world.replay /path/to/wiseScenarioWorld.json
```

The replay runner consumes `replay_event_stream` and the recorded
`api_call_record.llm_raw_response`; it does not regenerate decisions. It checks budget
consistency when snapshots provide a budget, normalizes known venue aliases, and checks
the Pizza Hill → Lux Bar 12-minute route against the Lux Bar service window. Unknown
routes or missing budgets are reported as unchecked. Events from distinct modes are
reported independently; the aggregate six-invariant claim is not treated as verified
unless individual invariant definitions are available.

## Tests

```bash
cd /Users/robotjang/walkerhill-simulation/scenario-world
uv run pytest
```

Tests use `fixtures/hillink_visit.json`; they do not require HILLINK to be running.

## Environment

- `HILLINK_BASE_URL` default `http://127.0.0.1:8994`
- `HILLINK_TIMEOUT_S` default `900`
- `SCENARIO_WORLD_DB` default `data/scenario_world.sqlite3`
- `HILLINK_PERSONA_LIBRARY` / `HILLINK_PERSONA_PUBLISH` default to the HILLINK repo
- `SCENARIO_REPORT_LLM` default `0` (also accepts `SCENARIO_LLM_ENABLED`)
- `SCENARIO_LLM_BASE_URL` OpenAI-compatible base URL; falls back to `LLM_BASE_URL`, `WISE_LLM_BASE_URL`, `OPENAI_BASE_URL`, then `https://api.openai.com/v1`
- `SCENARIO_LLM_API_KEY` falls back to `LLM_API_KEY`, `OPENAI_API_KEY`, `WISE_LLM_API_KEY`
- `SCENARIO_LLM_MODELS` ordered comma-separated fallback chain; falls back to `SCENARIO_LLM_MODEL` / `SCENARIO_REPORT_MODEL` / `LLM_MODEL_NAME` / `WISE_LLM_MODEL`
- `SCENARIO_LLM_JSON_MODELS` model chain for JSON interpretation; defaults to `SCENARIO_LLM_MODELS`
- `SCENARIO_LLM_MAX_CONTEXT` default `10000`; also accepts `LLM_MAX_CONTEXT`
- `SCENARIO_LLM_TIMEOUT_S` default `120`; falls back to `LLM_TIMEOUT`

To reuse the Mirofish devall Qwen/GLM endpoint without committing the key:

```bash
set -a
source /Users/robotjang/mirofish_patch/env.list
set +a

SCENARIO_REPORT_LLM=1 \
SCENARIO_LLM_MODELS="GLM-5.3-Flash,Qwen3.8-Flash-Next" \
SCENARIO_LLM_JSON_MODELS="GLM-5.3-Flash,Qwen3.8-Flash-Next" \
SCENARIO_LLM_MAX_CONTEXT=10000 \
uv run uvicorn scenario_world.main:app --host 127.0.0.1 --port 8770
```

The report chain prefers GLM for Markdown. `SCENARIO_LLM_JSON_MODELS` is used for menu-volume estimates, ReAct action generation, and interpretation; the example tries GLM first and falls back to Qwen if a request fails or returns invalid JSON. JSON requests use low reasoning for GLM and disable Qwen thinking so the completion budget is available for the JSON response. The adapter retries without `response_format` if the endpoint rejects it, and does not expose hidden reasoning as an answer.

Interpretation example:

```bash
curl -s http://127.0.0.1:8770/v1/simulations/<simulation-id>/interpretation \
  -H 'content-type: application/json' \
  -d '{"language":"ko","translate_ontology":true}'
```

## Boundary

The graph is an entity/relationship layer, not a replacement for HILLINK's price or behavior engine. Product prices shown in the graph are official starting-rate references, not confirmed sale prices. A completed simulation is an observed synthetic run, not a booking, actual sales result, calibrated revenue forecast, or causal estimate.
