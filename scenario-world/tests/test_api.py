from __future__ import annotations

import json
from dataclasses import replace

from fastapi.testclient import TestClient

from scenario_world.api import create_app
from scenario_world.llm import LLMClient, LLMResult


def test_configured_llm_client_is_used_by_default(settings, fixture_client):
    llm_settings = replace(settings, llm_enabled=True, llm_api_key="test-key")
    app = create_app(settings=llm_settings, hillink_client=fixture_client)

    assert isinstance(app.state.service.llm, LLMClient)
    assert app.state.service.llm.settings is llm_settings


def test_dashboard_is_served_with_static_assets(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)

    page = client.get("/")
    assert page.status_code == 200
    assert "Scenario World" in page.text
    assert "/static/styles.css" in page.text
    assert "/static/app.js" in page.text
    assert 'id="judgment-mode"' in page.text
    assert '<option value="llm_pilot" selected>Local LLM ReAct</option>' in page.text

    styles = client.get("/static/styles.css")
    assert styles.status_code == 200
    assert "--forest" in styles.text

    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "runSimulation" in script.text
    assert 'judgment_mode: $("judgment-mode").value' in script.text
    assert "interpretSimulation" in script.text
    assert "Room package ref. (KRW)" in script.text
    assert "Additional spend (KRW)" in script.text
    assert "Total incl. room (KRW)" in script.text
    assert "interpret-button" in page.text
    assert "translate-ontology" in page.text


def test_autonomy_dashboard_controls_are_present(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)
    page = client.get("/")
    script = client.get("/static/app.js")

    assert page.status_code == 200
    assert script.status_code == 200
    assert "renderAutonomyForecast" in script.text
    assert "Visited-venue quantity estimates" in script.text
    for marker in (
        'id="autonomy-panel"',
        'id="autonomy-form"',
        'id="autonomy-personas"',
        'id="autonomy-count"',
        'id="autonomy-intervention"',
        'id="autonomy-compare"',
        'id="autonomy-compare-hint"',
        'id="autonomy-seed"',
        'id="autonomy-run"',
        'id="autonomy-status"',
        'id="autonomy-error"',
        'id="autonomy-result"',
    ):
        assert marker in page.text


def test_autonomy_dashboard_exposes_both_engines_and_prompt(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    page = TestClient(app).get("/")

    assert page.status_code == 200
    assert 'id="autonomy-engine"' in page.text
    assert '<option value="llm_react">Scenario World LLM ReAct</option>' in page.text
    assert 'id="autonomy-prompt"' in page.text


def test_autonomy_meta_and_run_with_fixture(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)

    meta = client.get("/v1/autonomy/meta")
    assert meta.status_code == 200, meta.text
    body = meta.json()
    assert body["version"] == "autonomy_v1-fixture"
    assert "A02" in body["personas"]
    assert set(body["interventions"]) == {
        "none",
        "wine_fair_1300",
        "pool_check",
        "pizzahill_full",
    }

    response = client.post(
        "/v1/autonomy",
        json={
            "persona_ids": ["A02", "A04"],
            "mode": "many",
            "intervention": "wine_fair_1300",
            "compare": True,
            "seed": 0,
        },
    )
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["mode"] == "many"
    assert run["engine"]["llm_backend"] == "rules(LLM 호출 0)"
    assert run["request_echo"]["compare"] is True
    assert run["compare"]["A02"]["cls"] == "새 행동 선택(행사)"
    assert run["personas"]["A04"]["summary"]["spent_krw"] == 79000
    forecast = run["sales_forecast"]
    assert forecast["current"]["status"] == "no_supported_visits"
    assert {row["venue_id"] for row in forecast["current"]["uncovered_visits"]} == {
        "FOREST_PARK",
        "THE_BUFFET",
    }
    assert forecast["baseline"]["status"] == "no_supported_visits"


def test_autonomy_llm_react_preserves_intervention_comparison(settings, fixture_client, monkeypatch):
    class FakeAutonomyLLM(LLMClient):
        def __init__(self, cfg):
            super().__init__(cfg)
            self.payloads = []

        async def chat(
            self, *, system, user, temperature=0.2, max_tokens=800, json_mode=False
        ):
            payload = json.loads(user)
            self.payloads.append(payload)
            if payload.get("task") == "persona_menu_volume_estimate":
                estimates = [
                    {"visit_key": visit["visit_key"], "items": []}
                    for visit in payload["visits"]
                ]
                text = json.dumps({"estimates": estimates})
            else:
                if payload["turn"] == 1:
                    action = {
                        "rationale": "Dinner at Pizza Hill",
                        "action": "visit_and_spend",
                        "target": "PIZZA_HILL",
                        "time": "19:00",
                        "detail": "Dinner",
                        "amount_krw": 76000,
                    }
                else:
                    action = {
                        "rationale": "The day plan is complete",
                        "action": "finish",
                        "target": "",
                        "summary_note": "complete",
                    }
                text = json.dumps(action)
            return LLMResult(
                text=text,
                model="fake-autonomy-model",
                base_url="https://fake.local/v1",
            )

    llm_settings = replace(settings, llm_enabled=True, llm_api_key="test-key")
    fake_llm = FakeAutonomyLLM(llm_settings)
    app = create_app(
        settings=llm_settings,
        hillink_client=fixture_client,
        llm_client=fake_llm,
    )
    response = TestClient(app).post(
        "/v1/autonomy",
        json={
            "persona_ids": ["A02"],
            "mode": "one",
            "engine": "llm_react",
            "prompt": "Choose a dinner venue based on the persona and graph.",
            "intervention": "pizzahill_full",
            "compare": True,
            "seed": 12,
        },
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["engine"]["version"] == "scenario_world_llm_react_v1"
    assert result["engine"]["llm_backend"] == "Scenario World LLM ReAct"
    assert result["personas"]["A02"]["log"] == []
    assert result["personas"]["A02"]["blocked_actions"][0]["reason"] == (
        "Pizza Hill is fully booked during this time."
    )
    assert result["baseline"]["A02"]["log"][0]["loc"] == "PIZZA_HILL"

    # Replay branches must remain independent.
    assert result["replay"]["current"]["status"] == "not_available"

    baseline_native_events = result["baseline"]["A02"]["replay_event_stream"]
    baseline_replay = result["replay"]["baseline"]
    assert baseline_replay["events_in_stream"] == len(baseline_native_events)
    assert {event["event_id"] for event in baseline_replay["events"]} == {
        event["event_id"] for event in baseline_native_events
    }
    assert result["compare"]["A02"]["cls"] == "기존 행동 취소"
    assert result["compare"]["A02"]["cancelled"] == [["visit_and_spend", "PIZZA_HILL"]]
    forecast = result["sales_forecast"]
    assert forecast["current"]["status"] == "no_supported_visits"
    assert forecast["baseline"]["status"] == "estimated"
    assert forecast["baseline"]["fallback_visit_keys"] == ["A02:v0"]
    assert forecast["baseline"]["sku_totals"][0]["venue_id"] == "PIZZA_HILL"
    assert (
        forecast["baseline"]["sku_totals"][0]["estimate_basis"]
        == "rule_fallback_no_llm_items"
    )
    menu_payloads = [
        payload
        for payload in fake_llm.payloads
        if payload.get("task") == "persona_menu_volume_estimate"
    ]
    assert len(menu_payloads) == 1
    menu_visit = menu_payloads[0]["visits"][0]
    assert menu_visit["party_size"] == 1
    assert menu_visit["party_size_basis"] == "one_simulated_persona"
    assert menu_visit["action_amount_krw"] == 76000
    action_payloads = [payload for payload in fake_llm.payloads if "scenario_prompt" in payload]
    assert all(payload["scenario_prompt"] for payload in action_payloads)
    assert {payload["intervention"]["id"] for payload in action_payloads} == {
        "none",
        "pizzahill_full",
    }



    # Replay failure must not break Autonomy or Sales Forecast.
    def fail_replay(document):
        raise RuntimeError("simulated replay failure")

    monkeypatch.setattr("scenario_world.service.replay_scenario", fail_replay)

    failure_response = TestClient(app).post(
        "/v1/autonomy",
        json={
            "persona_ids": ["A02"],
            "mode": "one",
            "engine": "llm_react",
            "prompt": "Choose a dinner venue based on the persona and graph.",
            "intervention": "pizzahill_full",
            "compare": True,
            "seed": 12,
        },
    )

    assert failure_response.status_code == 200, failure_response.text
    failure_result = failure_response.json()
    assert "A02" in failure_result["personas"]
    assert "sales_forecast" in failure_result
    assert failure_result["replay"]["current"]["status"] == "not_available"
    assert failure_result["replay"]["baseline"]["status"] == "error"
    assert "simulated replay failure" in failure_result["replay"]["baseline"]["error"]

def test_autonomy_llm_react_resolves_dining_graph_alias(settings, fixture_client):
    class DiningAliasLLM(LLMClient):
        def __init__(self, cfg):
            super().__init__(cfg)
            self.payloads = []

        async def chat(
            self, *, system, user, temperature=0.2, max_tokens=800, json_mode=False
        ):
            payload = json.loads(user)
            self.payloads.append(payload)
            if payload.get("task") == "persona_menu_volume_estimate":
                estimates = [
                    {"visit_key": visit["visit_key"], "items": []}
                    for visit in payload["visits"]
                ]
                text = json.dumps({"estimates": estimates})
            elif payload["turn"] == 1:
                text = json.dumps(
                    {
                        "rationale": "Check dining venues",
                        "action": "query_graph",
                        "target": "dining_venues",
                        "time": "",
                        "detail": "dining lookup",
                        "amount_krw": 0,
                        "summary_note": "",
                    }
                )
            elif payload["turn"] == 2:
                text = json.dumps(
                    {
                        "rationale": "Lunch at the pavilion",
                        "action": "visit_and_spend",
                        "target": "THE_PAVILION",
                        "time": "12:30",
                        "detail": "Lunch",
                        "amount_krw": 0,
                        "summary_note": "",
                    }
                )
            else:
                text = json.dumps(
                    {
                        "rationale": "Done",
                        "action": "finish",
                        "target": "",
                        "time": "",
                        "detail": "",
                        "amount_krw": 0,
                        "summary_note": "complete",
                    }
                )
            return LLMResult(
                text=text,
                model="fake-autonomy-model",
                base_url="https://fake.local/v1",
            )

    llm_settings = replace(settings, llm_enabled=True, llm_api_key="test-key")
    fake_llm = DiningAliasLLM(llm_settings)
    app = create_app(
        settings=llm_settings,
        hillink_client=fixture_client,
        llm_client=fake_llm,
    )
    response = TestClient(app).post(
        "/v1/autonomy",
        json={
            "persona_ids": ["A02"],
            "mode": "one",
            "engine": "llm_react",
            "prompt": "Choose a lunch venue.",
            "intervention": "none",
            "seed": 7,
        },
    )

    assert response.status_code == 200, response.text
    result = response.json()
    persona = result["personas"]["A02"]
    first_trace = persona["react_trace"][0]
    assert first_trace["target"] == "dining_venues"
    venues = first_trace["observation"]["venues"]
    assert any(row["id"] == "venue:THE_PAVILION" for row in venues)
    assert persona["log"][0]["loc"] == "THE_PAVILION"
    first_action_payload = next(
        payload
        for payload in fake_llm.payloads
        if payload.get("turn") == 1 and "graph" in payload
    )
    targets = first_action_payload["graph"]["venue_targets"]
    assert any(
        row["id"] == "venue:THE_PAVILION" and row["menu_supported"] is True
        for row in targets
    )
    forecast = result["sales_forecast"]["current"]
    assert forecast["status"] == "estimated"
    assert forecast["visit_estimates"][0]["venue_id"] == "THE_PAVILION"
    assert forecast["visit_estimates"][0]["items"]
    assert result["data_quality"]["status"] == "consistent"
    assert persona["log"][0]["charge"] is None
    assert persona["log"][0]["charge_status"] == "price_unavailable"
    assert persona["summary"]["spent_krw"] is None
    assert persona["summary"]["spend_basis"] == "price_unavailable"


def test_autonomy_llm_react_supports_all_eleven_approved_personas(settings, fixture_client):
    class FinishLLM(LLMClient):
        async def chat(
            self, *, system, user, temperature=0.2, max_tokens=800, json_mode=False
        ):
            return LLMResult(
                text='{"rationale":"done","action":"finish","target":"","summary_note":"done"}',
                model="fake-autonomy-model",
                base_url="https://fake.local/v1",
            )

    persona_ids = [
        "A01",
        "A02",
        "A03",
        "A04",
        "A05",
        "A07",
        "A08",
        "A10",
        "blog41",
        "blog42",
        "blog43",
    ]
    llm_settings = replace(settings, llm_enabled=True, llm_api_key="test-key")
    app = create_app(
        settings=llm_settings,
        hillink_client=fixture_client,
        llm_client=FinishLLM(llm_settings),
    )
    response = TestClient(app).post(
        "/v1/autonomy",
        json={
            "persona_ids": persona_ids,
            "mode": "many",
            "engine": "llm_react",
        },
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert len(result["personas"]) == 11
    assert all(row["summary"]["completed"] for row in result["personas"].values())


def test_autonomy_llm_react_requires_llm_configuration(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    response = TestClient(app).post(
        "/v1/autonomy",
        json={"persona_ids": ["A02"], "mode": "one", "engine": "llm_react"},
    )

    assert response.status_code == 503
    assert "SCENARIO_REPORT_LLM=1" in response.json()["detail"]


def test_autonomy_rejects_invalid_requests(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)

    wrong_mode = client.post(
        "/v1/autonomy",
        json={"persona_ids": ["A02", "A04"], "mode": "one"},
    )
    assert wrong_mode.status_code == 422

    unknown_persona = client.post(
        "/v1/autonomy",
        json={"persona_ids": ["NO_SUCH_PERSONA"], "mode": "one"},
    )
    assert unknown_persona.status_code == 422

    unknown_intervention = client.post(
        "/v1/autonomy",
        json={"persona_ids": ["A02"], "mode": "one", "intervention": "free_text"},
    )
    assert unknown_intervention.status_code == 422


def test_simulation_with_fixture_hillink(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)
    response = client.post(
        "/v1/simulations",
        json={
            "name": "2026 Christmas family test",
            "prompt": "2대 1소 가족이 산타빌리지 3부와 조식을 어떻게 소비하는지 보고 싶다.",
            "persona_ids": ["A02"],
            "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
            "start_date": "2026-12-18",
            "include_ledger": True,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["hillink_request"]["scenario"]["event_card_id"] == "SANTA_KIDS_VILLAGE_2026"
    assert body["hillink_response"]["visit_id"] == "fixture-visit-20261218-A02"
    summary = body["hillink_response"]["plans"]["A02"]["summary"]
    assert summary["room_price_krw"] == 549000
    assert summary["additional_spend_krw"] == 182000
    assert summary["spent_krw"] == 731000
    assert body["hillink_response"]["operating_summary"]["total_spent_krw"] == 731000
    assert "731000" in body["report_markdown"]
    assert "549000" in body["report_markdown"]
    assert "182000" in body["report_markdown"]
    assert "Grand Hyvää" in body["report_markdown"]
    assert "실제 예약·매출·인과 효과가 아니다" in body["report_markdown"]
    assert body["hillink_response"]["sales_forecast"]["status"] == "no_supported_visits"
    assert "메뉴 소비량 추정" in body["report_markdown"]
    assert any(
        row["venue_id"] == "THE_BUFFET"
        for row in body["hillink_response"]["sales_forecast"]["uncovered_visits"]
    )
    assert body["report_source"] == "fallback"
    assert body["report_model"] is None

    fetched = client.get(f"/v1/simulations/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == body["id"]
    assert fetched.json()["report_source"] == "fallback"


def _run_fixture_simulation(client: TestClient) -> dict:
    response = client.post(
        "/v1/simulations",
        json={
            "prompt": "2대 1소 가족이 산타빌리지 3부와 조식을 어떻게 소비하는지 보고 싶다.",
            "persona_ids": ["A02"],
            "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
            "start_date": "2026-12-18",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_interpretation_fallback_and_ontology_translation(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)
    record = _run_fixture_simulation(client)

    response = client.post(
        f"/v1/simulations/{record['id']}/interpretation",
        json={"language": "ko", "translate_ontology": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "fallback"
    assert body["ontology_translation"] is True
    assert body["summary"]
    assert body["persona_readings"]
    first = body["persona_readings"][0]
    assert first["ontology_type"] == "가족·친족"
    assert first["ontology_label"] == "family / relatives"
    assert "객실 패키지 기준가 549,000원" in first["interpretation"]
    assert "부대 지출 182,000원" in first["interpretation"]
    assert "549,000원" in body["summary"]
    assert body["caveats"]

    raw = client.post(
        f"/v1/simulations/{record['id']}/interpretation",
        json={"language": "ko", "translate_ontology": False},
    )
    assert raw.status_code == 200
    assert raw.json()["persona_readings"][0]["ontology_label"] == "가족·친족"


def test_interpretation_uses_llm_client_when_enabled(settings, fixture_client):
    class FakeLLM:
        async def chat_one(self, **kwargs):
            if kwargs.get("json_mode"):
                return LLMResult(
                    text=json.dumps(
                        {
                            "summary": "LLM 해석 요약",
                            "persona_readings": [
                                {"persona_id": "A02", "interpretation": "LLM 페르소나 해석"}
                            ],
                            "signals": ["LLM signal"],
                            "next_validation": ["LLM validation"],
                            "caveats": ["LLM caveat"],
                        },
                        ensure_ascii=False,
                    ),
                    model=kwargs.get("model", "fake-qwen"),
                    base_url="http://fake",
                )
            return LLMResult(
                text="# LLM 보고서\n\nLLM이 생성한 관찰 보고서다.",
                model=kwargs.get("model", "fake-qwen"),
                base_url="http://fake",
            )

        async def chat(self, **kwargs):
            return await self.chat_one(model="fake-qwen", **kwargs)

    llm_settings = replace(settings, llm_enabled=True)
    app = create_app(
        settings=llm_settings,
        hillink_client=fixture_client,
        llm_client=FakeLLM(),
    )
    client = TestClient(app)
    record = _run_fixture_simulation(client)
    assert record["report_source"] == "llm"
    assert record["report_model"] == "fake-qwen"

    response = client.post(
        f"/v1/simulations/{record['id']}/interpretation",
        json={"language": "ko", "translate_ontology": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "llm"
    assert body["model"] == "test-model"
    assert body["summary"] == "LLM 해석 요약"
    assert body["persona_readings"][0]["interpretation"] == "LLM 페르소나 해석"


def test_interpretation_unknown_simulation_returns_404(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)
    response = client.post(
        "/v1/simulations/sim_missing/interpretation",
        json={"language": "ko", "translate_ontology": True},
    )
    assert response.status_code == 404


def test_graph_and_persona_endpoints(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["personas_runnable"] >= 3

    persona = client.get("/v1/graph/personas/A02")
    assert persona.status_code == 200
    assert any(edge["kind"] == "ELIGIBLE_FOR" for edge in persona.json()["edges"])

    personas = client.get("/v1/personas")
    assert personas.status_code == 200
    assert all(row["demo"] for row in personas.json())


def test_unknown_persona_is_rejected(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)
    response = client.post(
        "/v1/simulations",
        json={
            "prompt": "unknown persona",
            "persona_ids": ["NO_SUCH_PERSONA"],
            "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
            "start_date": "2026-12-18",
        },
    )
    assert response.status_code == 422


def test_llm_pilot_simulation_runs_per_persona_actions(settings, fixture_client):
    from dataclasses import replace
    from scenario_world.llm import LLMClient, LLMResult

    class FakePilotLLM(LLMClient):
        def __init__(self, cfg):
            super().__init__(cfg)
            self.calls = []
            self.turn_replies = [
                '{"rationale": "check venues", "action": "query_graph", "target": "all_venues"}',
                '{"rationale": "included santa village", "action": "visit_and_spend", "target": "FOREST_PARK", "time": "15:20", "detail": "Santa Village", "amount_krw": 0}',
                '{"rationale": "family dinner", "action": "visit_and_spend", "target": "PIZZA_HILL", "time": "18:30", "detail": "Dinner", "amount_krw": 85000}',
                '{"rationale": "done", "action": "finish", "target": "", "summary_note": "ontology-grounded"}',
                '{"estimates":[{"visit_key":"A02:v1","items":[]}]}',
            ]

        async def chat(self, *, system, user, temperature=0.2, max_tokens=1800, json_mode=False):
            self.calls.append((user, json_mode))
            if json_mode:
                return LLMResult(
                    text=self.turn_replies.pop(0),
                    model="fake-pilot-model",
                    base_url="https://fake.local/v1",
                )
            return LLMResult(
                text="# LLM Pilot Report\n- A02 spent 85,000 KRW.",
                model="fake-pilot-model",
                base_url="https://fake.local/v1",
            )

    llm_settings = replace(settings, llm_enabled=True, llm_api_key="test-key")
    fake_llm = FakePilotLLM(llm_settings)
    app = create_app(settings=llm_settings, hillink_client=fixture_client, llm_client=fake_llm)
    client = TestClient(app)

    response = client.post(
        "/v1/simulations",
        json={
            "prompt": "가족 페르소나 A02의 LLM 액션 시뮬레이션 테스트",
            "persona_ids": ["A02"],
            "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
            "start_date": "2026-12-18",
            "judgment_mode": "llm_pilot",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["hillink_response"]["engine"] == "llm_pilot"
    plan_a02 = body["hillink_response"]["plans"]["A02"]
    assert plan_a02["summary"]["room_price_krw"] == 549000
    assert plan_a02["summary"]["additional_spend_krw"] == 85000
    assert plan_a02["summary"]["spent_krw"] == 634000
    assert plan_a02["summary"]["n_actions"] == 2
    assert plan_a02["summary"]["turns"] == 4
    assert body["hillink_response"]["operating_summary"]["total_spent_krw"] == 634000
    assert json.loads(fake_llm.calls[2][0])["state"]["spent_krw"] == 549000
    assert plan_a02["react_trace"][0]["action"] == "query_graph"
    assert "venues" in plan_a02["react_trace"][0]["observation"]
    assert body["report_source"] == "llm"
    forecast = body["hillink_response"]["sales_forecast"]
    assert forecast["status"] == "estimated"
    assert forecast["fallback_visit_keys"] == ["A02:v1"]
    assert forecast["sku_totals"][0]["venue_id"] == "PIZZA_HILL"
    assert forecast["sku_totals"][0]["estimated_quantity"] >= 1
    assert forecast["sku_totals"][0]["estimate_basis"] == "rule_fallback_no_llm_items"
    assert len(fake_llm.calls) == 6


def test_llm_pilot_fails_cleanly_when_llm_disabled(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)
    response = client.post(
        "/v1/simulations",
        json={
            "prompt": "LLM off check",
            "persona_ids": ["A02"],
            "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
            "start_date": "2026-12-18",
            "judgment_mode": "llm_pilot",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert "SCENARIO_REPORT_LLM=1" in body["error"]


def test_llm_pilot_retries_invalid_json_action(settings, fixture_client):
    from scenario_world.llm import LLMClient, LLMResult

    class RetryPilotLLM(LLMClient):
        def __init__(self, cfg):
            super().__init__(cfg)
            self.action_replies = [
                '{"action": "finish"',
                '{"rationale": "", "action": "finish", "target": "", "summary_note": "done"}',
            ]

        async def chat(self, *, system, user, temperature=0.2, max_tokens=1800, json_mode=False):
            if json_mode:
                text = self.action_replies.pop(0)
                return LLMResult(text=text, model="fake-pilot-model", base_url="https://fake.local/v1")
            return LLMResult(
                text="# Pilot report",
                model="fake-pilot-model",
                base_url="https://fake.local/v1",
            )

    llm_settings = replace(settings, llm_enabled=True, llm_api_key="test-key")
    app = create_app(
        settings=llm_settings,
        hillink_client=fixture_client,
        llm_client=RetryPilotLLM(llm_settings),
    )
    response = TestClient(app).post(
        "/v1/simulations",
        json={
            "prompt": "Retry invalid action JSON",
            "persona_ids": ["A02"],
            "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
            "start_date": "2026-12-18",
            "judgment_mode": "llm_pilot",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    plan = body["hillink_response"]["plans"]["A02"]
    assert plan["summary"]["turns"] == 1
    assert plan["react_trace"][0]["action"] == "finish"


def test_simulation_allows_all_eleven_approved_personas(settings, fixture_client):
    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)

    personas = client.get("/v1/personas", params={"approved_only": True})
    assert personas.status_code == 200
    approved = sorted(row["id"] for row in personas.json())
    assert len(approved) == 11

    response = client.post(
        "/v1/simulations",
        json={
            "prompt": "Run every approved persona together",
            "persona_ids": approved,
            "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
            "start_date": "2026-12-18",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["request"]["persona_ids"] == approved

    too_many = client.post(
        "/v1/simulations",
        json={"prompt": "Too many", "persona_ids": approved + ["A02"]},
    )
    assert too_many.status_code == 422

    not_approved = client.post(
        "/v1/simulations",
        json={"prompt": "Unknown persona", "persona_ids": ["NO_SUCH_PERSONA"]},
    )
    assert not_approved.status_code == 422


def test_persona_display_mapping_mirrors_hillink_registry(settings, fixture_client):
    from scenario_world.personas import display_identity

    app = create_app(settings=settings, hillink_client=fixture_client)
    client = TestClient(app)

    personas = client.get("/v1/personas", params={"approved_only": True}).json()
    assert len(personas) == 11
    by_id = {row["id"]: row for row in personas}
    assert by_id["A01"]["display_id"] == "No.0001"
    assert by_id["A02"]["no"] == "0002"
    assert by_id["A02"]["display_id"] == "No.0002"
    assert by_id["A02"]["p_id"] is None
    assert by_id["blog43"]["display_id"] == "No.0011"
    assert all(row["display_id"].startswith("No.") for row in personas)

    graph = client.get("/v1/graph").json()
    node = next(row for row in graph["nodes"] if row["id"] == "persona:A02")
    assert node["label"] == "No.0002"
    assert node["attrs"]["persona_id"] == "A02"
    assert node["attrs"]["display_id"] == "No.0002"
    assert node["attrs"]["no"] == "0002"

    # p_id wins over No.<no>, mirroring HILLINK's dno()
    assert display_identity("A02", {"no": "0002", "p_id": "P-0002"}) == ("P-0002", "0002", "P-0002")
    assert display_identity("A02", {"no": "0002", "p_id": None}) == (None, "0002", "No.0002")
    assert display_identity("A02", {}) == (None, None, "A02")

    script = client.get("/static/app.js").text
    assert "personaDisplay" in script
    assert "display_id" in script


def test_missing_or_malformed_display_registry_falls_back_to_raw_ids(tmp_path, settings):
    from scenario_world.personas import PersonaCatalog, load_display_registry

    fallback = PersonaCatalog.from_settings(
        replace(settings, persona_display_registry_path=tmp_path / "missing.js")
    )
    assert fallback.by_id["A02"].display_id == "A02"
    assert fallback.by_id["A02"].p_id is None
    assert fallback.display_id_for("A02") == "A02"

    malformed = tmp_path / "display_registry.js"
    malformed.write_text("window.HL_DISPLAY = { not json", encoding="utf-8")
    assert load_display_registry(malformed) == {}
