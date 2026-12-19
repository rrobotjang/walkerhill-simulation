from scenario_world.llm_pilot import _hillink_action_code


def test_lunch_restaurant_mapping():
    assert _hillink_action_code("GEUMRYONG", "점심 식사", "", "none", "12:00") == "lunch_geumryong"
    assert _hillink_action_code("ONDAL", "점심 식사", "", "none", "12:00") == "lunch_ondal"
    assert _hillink_action_code("MOEGI", "점심 식사", "", "none", "12:00") == "lunch_moegi"
    assert _hillink_action_code("MYONGWOLGWAN", "점심 식사", "", "none", "12:00") == "lunch_myongwol"
    assert _hillink_action_code("PIZZA_HILL", "점심 식사", "", "none", "12:00") == "lunch_pizzahill"


def test_dinner_intent_uses_hillink_dinner_engine():
    assert _hillink_action_code("GEUMRYONG", "저녁 식사", "", "none", "18:00") == "dinner"


def test_non_meal_venue_visits():
    assert _hillink_action_code("THE_PAVILION", "커피 마시기", "", "none", "14:00") == "cafe"
    assert _hillink_action_code("LE_PASSAGE", "베이커리 방문", "", "none", "14:00") == "bakery"
    assert _hillink_action_code("POOL", "수영", "", "none", "14:00") == "pool"
    assert _hillink_action_code("SKYARD", "족욕", "", "none", "14:00") == "footbath"


def test_meal_venues_require_meal_intent():
    assert _hillink_action_code("GEUMRYONG", "산책 후 방문", "", "none", "12:00") is None
    assert _hillink_action_code("ROOM_MEAL", "객실에서 휴식", "", "none", "12:00") is None


def test_unsupported_venues_are_rejected():
    assert _hillink_action_code("DOUGLAS_LOUNGE", "라운지 방문", "", "none", "14:00") is None
    assert _hillink_action_code("THE_BUFFET", "식사", "", "none", "12:00") is None


def test_wine_fair_requires_explicit_intent_and_intervention():
    assert _hillink_action_code("FOREST_PARK", "와인페어 참여", "", "wine_fair_1300", "13:00", True) == "wine_fair"
    assert _hillink_action_code("FOREST_PARK", "와인페어 참여", "", "none", "13:00", True) == "forest_walk"
    assert _hillink_action_code("FOREST_PARK", "일반 산책", "", "wine_fair_1300", "13:00", False) == "forest_walk"


def test_evening_time_overrides_explicit_lunch_word_current_behavior():
    # 현재 구현의 경계 동작을 고정해 두고, 정책 변경 여부를 별도로 결정한다.
    assert _hillink_action_code("GEUMRYONG", "점심 식사", "", "none", "18:00") == "dinner"
