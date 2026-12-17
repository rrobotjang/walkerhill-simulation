from __future__ import annotations

from pathlib import Path

import pytest

from scenario_world.config import Settings
from scenario_world.hillink import FixtureHillinkClient

ROOT = Path(__file__).resolve().parents[1]
HILLINK_ROOT = Path("/Users/robotjang/Hillink")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        hillink_base_url="http://127.0.0.1:8994",
        hillink_timeout_s=10.0,
        db_path=tmp_path / "scenario_world.sqlite3",
        persona_library_path=HILLINK_ROOT
        / "hillink"
        / "timeline"
        / "viewer"
        / "static"
        / "persona_library.json",
        persona_publish_path=HILLINK_ROOT
        / "hillink"
        / "timeline"
        / "viewer"
        / "static"
        / "persona_publish.json",
        persona_display_registry_path=HILLINK_ROOT
        / "hillink"
        / "timeline"
        / "viewer"
        / "static"
        / "display_registry.js",
        llm_enabled=False,
        llm_base_url="http://127.0.0.1:11434/v1",
        llm_api_key=None,
        llm_models=("test-model",),
        llm_json_models=("test-model",),
        llm_timeout_s=10.0,
        llm_max_context=10000,
    )


@pytest.fixture
def fixture_client() -> FixtureHillinkClient:
    return FixtureHillinkClient(ROOT / "fixtures" / "hillink_visit.json")
