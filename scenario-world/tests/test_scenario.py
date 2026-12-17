from __future__ import annotations

import pytest

from scenario_world.models import ScenarioRequest
from scenario_world.products import PRODUCT_BY_ID, eligible_product_ids
from scenario_world.scenario import build_visit_payload


def test_christmas_payload_uses_hillink_contract():
    request = ScenarioRequest(
        prompt="2대 1소 가족이 산타빌리지 3부와 조식을 어떻게 소비하는지 보고 싶다.",
        persona_ids=["A02"],
        package_id="SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
        start_date="2026-12-18",
    )
    payload = build_visit_payload(request, ["A02"])
    assert payload["behavior_engine"] == "m4_c01"
    assert payload["judgment_mode"] == "rules"
    assert payload["scenario"]["event_card_id"] == "SANTA_KIDS_VILLAGE_2026"
    assert payload["scenario"]["entitlements"]["A02"] == {
        "selected_package": True,
        "package_id": "SANTA_PKG_2026_GRAND_HYVAA_JOULUA",
        "included_people": 3,
    }
    assert payload["scenario"]["assumptions"]["booked_sessions"]["A02"] == {
        "date": "2026-12-18",
        "start": "15:20",
    }
    condition = payload["visit_conditions"]["A02"]
    assert condition["building"] == "GRAND"
    assert condition["party_composition"]["adult_count"] == 2
    assert condition["party_composition"]["children"][0]["age_months"] == 60


def test_vista_package_requires_vista_building():
    request = ScenarioRequest(
        prompt="비스타 패키지 테스트",
        persona_ids=["A02"],
        package_id="SANTA_PKG_2026_VISTA_SIGNATURE",
        building="GRAND",
        start_date="2026-12-18",
    )
    with pytest.raises(ValueError, match="requires building=VISTA"):
        build_visit_payload(request, ["A02"])


def test_reference_product_is_not_runnable():
    request = ScenarioRequest(
        prompt="brief reference",
        persona_ids=["A02"],
        package_id="BRIEF_GRAND_SANTA_NIGHT_VILLAGE",
        start_date="2026-12-18",
    )
    with pytest.raises(ValueError, match="not runnable"):
        build_visit_payload(request, ["A02"])


def test_no_event_couple_payload_omits_santa_scenario():
    request = ScenarioRequest(
        prompt="크리스마스 커플 기념일 Grand 일반 숙박·다이닝",
        persona_ids=["A03"],
        package_id="SANTA_PKG_2026_GRAND_JOULUA",
        party_size=2,
        adult_count=2,
        child_age_months=0,
        visit_purpose="anniversary",
        event_enabled=False,
    )
    payload = build_visit_payload(request, ["A03"])
    assert payload["scenario"] is None
    condition = payload["visit_conditions"]["A03"]
    assert condition["building"] == "GRAND"
    assert condition["party_size"] == 2
    assert condition["party_composition"]["children"] == []
    assert condition["visit_purpose"] == "anniversary"


def test_douglas_solo_no_event_payload():
    product = PRODUCT_BY_ID["DOUGLAS_SOLO_CHRISTMAS_2026"]
    assert product.price_krw == 730_000
    assert "DOUGLAS_SOLO_CHRISTMAS_2026" in eligible_product_ids("혼자")

    request = ScenarioRequest(
        prompt="혼자 Douglas 크리스마스 1박 휴식",
        persona_ids=["A04"],
        package_id="DOUGLAS_SOLO_CHRISTMAS_2026",
        building="DOUGLAS",
        party_size=1,
        adult_count=1,
        child_age_months=0,
        visit_purpose="rest",
        event_enabled=False,
    )
    payload = build_visit_payload(request, ["A04"])
    assert payload["scenario"] is None
    condition = payload["visit_conditions"]["A04"]
    assert condition["building"] == "DOUGLAS"
    assert condition["party_size"] == 1
    assert condition["party_composition"] == {"adult_count": 1, "children": []}
    assert condition["visit_purpose"] == "rest"


def test_santa_event_rejects_solo_party():
    with pytest.raises(ValueError, match="party_size=2 or 3"):
        ScenarioRequest(
            prompt="산타 이벤트는 혼자 불가",
            persona_ids=["A04"],
            package_id="DOUGLAS_SOLO_CHRISTMAS_2026",
            building="DOUGLAS",
            party_size=1,
            adult_count=1,
            child_age_months=0,
            event_enabled=True,
        )
