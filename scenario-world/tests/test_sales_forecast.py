from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

from scenario_world.llm import LLMClient, LLMResult
from scenario_world.models import AutonomyRequest, Persona, ScenarioRequest
from scenario_world.personas import PersonaCatalog
from scenario_world.sales_forecast import (
    _catalog,
    _products_by_venue,
    estimate_autonomy_sales_volume,
    estimate_sales_volume,
    reconcile_autonomy_forecast,
)



def _persona_catalog() -> PersonaCatalog:
    persona = Persona(
        id="A02",
        type_group="가족",
        ontology_type="가족·친족",
        sim=True,
        demo=True,
        name="가족 방문객",
    )
    return PersonaCatalog(
        personas=[persona],
        approved_ids={"A02"},
        registry={},
    )



def _request() -> ScenarioRequest:
    return ScenarioRequest(prompt="가족의 업장별 메뉴 소비량을 추정한다.", persona_ids=["A02"])


def _response() -> dict:
    return {
        "plans": {
            "A02": {
                "scenes": [
                    {"time": "18:00", "venue_id": "THE_PAVILION"},
                    {"time": "19:00", "venue_id": "THE_BUFFET"},
                    {"time": "20:59", "venue_id": "LE_PASSAGE"},
                    {"time": "21:00", "venue_id": "LE_PASSAGE"},
                ]
            }
        },
        "visits": {"A02": {"party_size": 3}},
    }


def test_estimate_uses_only_visited_supported_venue_and_keeps_boundary(settings):
    settings = replace(settings, llm_enabled=True)
    product = _products_by_venue()["THE_PAVILION"][0]

    class FakeLLM:
        user = ""

        async def chat(self, **kwargs):
            self.user = kwargs["user"]
            return LLMResult(
                text=json.dumps(
                    {
                        "estimates": [
                            {
                                "visit_key": "A02:v0",
                                "items": [{"sku_id": product["sku_id"], "quantity": 2}],
                            }
                        ]
                    }
                ),
                model="test-model",
                base_url="http://test",
            )

    llm = FakeLLM()
    result = asyncio.run(
        estimate_sales_volume(
            _request(),
            ["A02"],
            _response(),
            _persona_catalog(),
            settings,
            llm,
        )
    )

    sent = json.loads(llm.user)
    assert result["status"] == "estimated"
    assert result["sku_totals"][0]["venue_id"] == "THE_PAVILION"
    assert result["sku_totals"][0]["estimated_quantity"] == 2
    assert [row["venue_id"] for row in sent["visits"]] == ["THE_PAVILION"]
    assert sent["visits"][0]["persona_type_group"] == "가족"
    assert set(sent["menus_by_venue"]) == {"THE_PAVILION"}
    uncovered = [
        (row["venue_id"], row["time"], row["reason"])
        for row in result["uncovered_visits"]
    ]
    assert uncovered == [
        ("THE_BUFFET", "19:00", "NO_OFFICIAL_HANDOVER_MENU"),
        ("LE_PASSAGE", "20:59", "NO_OFFICIAL_HANDOVER_MENU"),
        ("RE_BAR", "21:00", "RE_BAR_MENU_NOT_PROVIDED"),
    ]


def test_autonomy_estimates_current_and_baseline_from_action_logs(settings):
    settings = replace(settings, llm_enabled=True)
    product = _products_by_venue()["MOEGI"][0]

    class FakeLLM(LLMClient):
        def __init__(self):
            self.payloads = []
            self.quantities = [2, 1]

        async def chat(self, **kwargs):
            payload = json.loads(kwargs["user"])
            self.payloads.append(payload)
            visit = payload["visits"][0]
            return LLMResult(
                text=json.dumps(
                    {
                        "estimates": [
                            {
                                "visit_key": visit["visit_key"],
                                "items": [{"sku_id": product["sku_id"], "quantity": self.quantities.pop(0)}],
                            }
                        ]
                    }
                ),
                model="test-model",
                base_url="http://test",
            )

    request = AutonomyRequest(
        persona_ids=["A02"],
        mode="one",
        engine="llm_react",
        intervention="pizzahill_full",
        compare=True,
    )
    response = {
        "personas": {
            "A02": {
                "visit": {"party_size": 2},
                "log": [
                    {
                        "t": "18:00",
                        "loc": "MOEGI",
                        "domain": "식음",
                        "label": "Dinner",
                        "charge": {"krw": 47000, "status": "LLM estimate"},
                    },
                    {"t": "21:00", "loc": "LE_PASSAGE", "domain": "바"},
                    {"t": "17:00", "loc": "FOREST_PARK", "label": "와인페어", "domain": "식음"},
                ],
            }
        },
        "baseline": {
            "A02": {
                "log": [
                    {
                        "t": "18:00",
                        "loc": "MOEGI",
                        "domain": "식음",
                        "label": "Dinner",
                        "charge": {"krw": 47000, "status": "LLM estimate"},
                    },
                    {"t": "19:00", "loc": "THE_BUFFET", "domain": "식음"},
                ]
            }
        },
    }
    llm = FakeLLM()
    result = asyncio.run(
        estimate_autonomy_sales_volume(
            request,
            ["A02"],
            response,
            _persona_catalog(),
            settings,
            llm,
        )
    )

    assert result["current"]["sku_totals"][0]["estimated_quantity"] == 2
    assert result["baseline"]["sku_totals"][0]["estimated_quantity"] == 1
    assert result["sku_delta"][0]["delta"] == 1
    assert [set(payload["menus_by_venue"]) for payload in llm.payloads] == [
        {"MOEGI"},
        {"MOEGI"},
    ]
    assert all(
        payload["visits"][0]["action_amount_krw"] == 47000
        and payload["visits"][0]["action_label"] == "Dinner"
        for payload in llm.payloads
    )
    assert {row["venue_id"] for row in result["current"]["uncovered_visits"]} == {
        "RE_BAR",
        "FOREST_PARK",
    }
    assert result["baseline"]["uncovered_visits"][0]["venue_id"] == "THE_BUFFET"


def test_empty_llm_menu_for_positive_action_uses_catalog_fallback(settings):
    settings = replace(settings, llm_enabled=True)

    class EmptyMenuLLM(LLMClient):
        async def chat(self, **kwargs):
            payload = json.loads(kwargs["user"])
            return LLMResult(
                text=json.dumps(
                    {
                        "estimates": [
                            {"visit_key": visit["visit_key"], "items": []}
                            for visit in payload["visits"]
                        ]
                    }
                ),
                model="test-model",
                base_url="http://test",
            )

    request = AutonomyRequest(
        persona_ids=["A02"],
        mode="one",
        engine="llm_react",
    )
    response = {
        "personas": {
            "A02": {
                "visit": {
                    "party_size": 1,
                    "party_size_basis": "one_simulated_persona",
                },
                "log": [
                    {
                        "t": "19:00",
                        "loc": "PIZZA_HILL",
                        "domain": "식음",
                        "label": "Dinner",
                        "charge": {"krw": 76000, "status": "LLM estimate"},
                    }
                ],
            }
        }
    }

    result = asyncio.run(
        estimate_autonomy_sales_volume(
            request,
            ["A02"],
            response,
            _persona_catalog(),
            settings,
            EmptyMenuLLM(settings),
        )
    )

    current = result["current"]
    assert current["status"] == "estimated"
    assert current["fallback_visit_keys"] == ["A02:v0"]
    assert current["sku_totals"][0]["venue_id"] == "PIZZA_HILL"
    assert current["sku_totals"][0]["estimated_quantity"] >= 1
    assert current["sku_totals"][0]["estimate_basis"] == "rule_fallback_no_llm_items"
    assert "Rule fallback" in " ".join(current["limitations"])


def test_empty_llm_menu_for_zero_amount_llm_action_uses_catalog_fallback(settings):
    settings = replace(settings, llm_enabled=True)

    class EmptyMenuLLM(LLMClient):
        async def chat(self, **kwargs):
            payload = json.loads(kwargs["user"])
            return LLMResult(
                text=json.dumps(
                    {
                        "estimates": [
                            {"visit_key": visit["visit_key"], "items": []}
                            for visit in payload["visits"]
                        ]
                    }
                ),
                model="test-model",
                base_url="http://test",
            )

    request = AutonomyRequest(
        persona_ids=["A02"],
        mode="one",
        engine="llm_react",
    )
    response = {
        "personas": {
            "A02": {
                "visit": {
                    "party_size": 1,
                    "party_size_basis": "one_simulated_persona",
                },
                "log": [
                    {
                        "t": "08:00",
                        "loc": "MOEGI",
                        "domain": "식음",
                        "label": "Included breakfast",
                        "charge": 0,
                        "source": "llm_react",
                    }
                ],
            }
        }
    }

    result = asyncio.run(
        estimate_autonomy_sales_volume(
            request,
            ["A02"],
            response,
            _persona_catalog(),
            settings,
            EmptyMenuLLM(settings),
        )
    )

    current = result["current"]
    assert current["status"] == "estimated"
    assert current["fallback_visit_keys"] == ["A02:v0"]
    assert current["sku_totals"][0]["venue_id"] == "MOEGI"
    assert current["sku_totals"][0]["estimate_basis"] == "rule_fallback_no_llm_items"


def test_cross_venue_sku_is_rejected_as_failed_estimate(settings):
    settings = replace(settings, llm_enabled=True)
    wrong_venue_sku = _products_by_venue()["MOEGI"][0]["sku_id"]

    class FakeLLM:
        async def chat(self, **_kwargs):
            assert _kwargs["json_mode"] is True
            return LLMResult(
                text=json.dumps(
                    {
                        "estimates": [
                            {
                                "visit_key": "A02:v0",
                                "items": [{"sku_id": wrong_venue_sku, "quantity": 1}],
                            }
                        ]
                    }
                ),
                model="test-model",
                base_url="http://test",
            )

    result = asyncio.run(
        estimate_sales_volume(
            _request(),
            ["A02"],
            _response(),
            _persona_catalog(),
            settings,
            FakeLLM(),
        )
    )

    assert result["status"] == "failed"
    assert "outside visited venue THE_PAVILION" in result["error"]
    assert result["sku_totals"] == []


def test_catalog_is_hash_verified_against_handover_menu_files():
    data = _catalog()
    assert data["provenance"]["match_rule"].startswith("Product source_sha256")
    assert len(data["products"]) == 152
    assert len(data["menu_sources"]) == 8
    assert sum(row["structured_product_count"] == 0 for row in data["menu_sources"]) == 1


def test_saved_live_a02_pilot_reconciles_contradictory_narrative():
    fixture_path = (
        Path(__file__).parent / "fixtures" / "live_llm_react_a02_pilot.json"
    )
    response = json.loads(fixture_path.read_text(encoding="utf-8"))
    persona = response["personas"]["A02"]
    action = persona["log"][0]
    forecast = response["sales_forecast"]["current"]

    assert action["charge"] == 0
    assert "메뉴 데이터 없음" in action["label"]
    assert forecast["status"] == "estimated"
    assert forecast["visit_estimates"][0]["items"]

    reconciled = reconcile_autonomy_forecast(response, response["sales_forecast"])

    assert reconciled["data_quality"]["status"] == "reconciled"
    assert reconciled["data_quality"]["conflict_count"] == 1
    assert reconciled["data_quality"]["conflicts"][0]["venue_id"] == "THE_PAVILION"
    assert "메뉴 데이터 없음" not in action["label"]
    assert "공식 메뉴 카탈로그 기준 추정" in action["why"]
    assert action["reconciliation"]["status"] == "forecast_replaced_conflicting_narrative"
    assert action["forecast_items"][0]["sku_id"] == "HC-MENU-203"
    assert "메뉴 데이터 없음" not in forecast["visit_estimates"][0]["action_label"]
    assert action["charge"] is None
    assert action["charge_status"] == "price_unavailable"
    assert persona["summary"]["spent_krw"] is None
    assert persona["summary"]["spend_basis"] == "price_unavailable"
    assert persona["summary"]["completed"] is False
