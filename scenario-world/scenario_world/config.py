from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HILLINK_ROOT = Path("/Users/robotjang/Hillink")


def _load_dotenv_files(env_dir: Path | None = None) -> None:
    """Load .env.local then .env into os.environ without overriding existing vars."""
    root = env_dir or PROJECT_ROOT
    for filename in (".env.local", ".env"):
        path = root / filename
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, value = line.split("=", 1)
            key = key.strip()
            if not key:
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            os.environ.setdefault(key, value)


def _first_env(*names: str, default: str | None = None) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


def _parse_models(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _llm_models_from_env() -> tuple[str, ...]:
    models = _parse_models(os.getenv("SCENARIO_LLM_MODELS"))
    if models:
        return models
    single = _first_env(
        "SCENARIO_LLM_MODEL",
        "SCENARIO_REPORT_MODEL",
        "LLM_MODEL_NAME",
        "WISE_LLM_MODEL",
        "OPENAI_MODEL",
    )
    return (single,) if single else ("gpt-4.1-mini",)


def _llm_json_models_from_env(fallback: tuple[str, ...]) -> tuple[str, ...]:
    return _parse_models(os.getenv("SCENARIO_LLM_JSON_MODELS")) or fallback


@dataclass(frozen=True, slots=True)
class Settings:
    hillink_base_url: str
    hillink_timeout_s: float
    db_path: Path
    persona_library_path: Path
    persona_publish_path: Path
    persona_display_registry_path: Path
    llm_enabled: bool
    llm_base_url: str
    llm_api_key: str | None
    llm_models: tuple[str, ...]
    llm_json_models: tuple[str, ...]
    llm_timeout_s: float
    llm_max_context: int

    @classmethod
    def from_env(cls, env_dir: Path | None = None) -> "Settings":
        _load_dotenv_files(env_dir)
        hillink_root = Path(os.getenv("HILLINK_ROOT", str(DEFAULT_HILLINK_ROOT)))
        llm_models = _llm_models_from_env()
        return cls(
            hillink_base_url=os.getenv("HILLINK_BASE_URL", "http://127.0.0.1:8994").rstrip("/"),
            hillink_timeout_s=float(os.getenv("HILLINK_TIMEOUT_S", "900")),
            db_path=Path(os.getenv("SCENARIO_WORLD_DB", str(PROJECT_ROOT / "data" / "scenario_world.sqlite3"))),
            persona_library_path=Path(
                os.getenv(
                    "HILLINK_PERSONA_LIBRARY",
                    str(hillink_root / "hillink" / "timeline" / "viewer" / "static" / "persona_library.json"),
                )
            ),
            persona_publish_path=Path(
                os.getenv(
                    "HILLINK_PERSONA_PUBLISH",
                    str(hillink_root / "hillink" / "timeline" / "viewer" / "static" / "persona_publish.json"),
                )
            ),
            persona_display_registry_path=Path(
                os.getenv(
                    "HILLINK_DISPLAY_REGISTRY",
                    str(hillink_root / "hillink" / "timeline" / "viewer" / "static" / "display_registry.js"),
                )
            ),
            llm_enabled=_first_env("SCENARIO_REPORT_LLM", "SCENARIO_LLM_ENABLED", default="0") == "1",
            llm_base_url=(
                _first_env(
                    "SCENARIO_LLM_BASE_URL",
                    "LLM_BASE_URL",
                    "WISE_LLM_BASE_URL",
                    "OPENAI_BASE_URL",
                    "OPENAI_API_BASE",
                    default="https://api.openai.com/v1",
                )
                or "https://api.openai.com/v1"
            ).rstrip("/"),
            llm_api_key=_first_env(
                "SCENARIO_LLM_API_KEY",
                "LLM_API_KEY",
                "OPENAI_API_KEY",
                "WISE_LLM_API_KEY",
            ),
            llm_models=llm_models,
            llm_json_models=_llm_json_models_from_env(llm_models),
            llm_timeout_s=float(
                _first_env("SCENARIO_LLM_TIMEOUT_S", "LLM_TIMEOUT", default="120") or "120"
            ),
            llm_max_context=int(
                _first_env(
                    "SCENARIO_LLM_MAX_CONTEXT", "LLM_MAX_CONTEXT", default="10000"
                )
                or "10000"
            ),
        )
