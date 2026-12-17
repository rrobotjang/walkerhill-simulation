from __future__ import annotations

import asyncio
from dataclasses import replace

from scenario_world.config import Settings
from scenario_world.llm import LLMClient, LLMError, LLMResult, _extract_text


def test_settings_llm_env(monkeypatch, tmp_path):
    for name in (
        "SCENARIO_LLM_BASE_URL",
        "LLM_BASE_URL",
        "WISE_LLM_BASE_URL",
        "OPENAI_BASE_URL",
        "OPENAI_API_BASE",
        "SCENARIO_LLM_API_KEY",
        "LLM_API_KEY",
        "OPENAI_API_KEY",
        "WISE_LLM_API_KEY",
        "SCENARIO_LLM_MODELS",
        "SCENARIO_LLM_JSON_MODELS",
        "SCENARIO_LLM_MODEL",
        "SCENARIO_REPORT_MODEL",
        "LLM_MODEL_NAME",
        "WISE_LLM_MODEL",
        "OPENAI_MODEL",
        "SCENARIO_LLM_TIMEOUT_S",
        "LLM_TIMEOUT",
        "SCENARIO_LLM_MAX_CONTEXT",
        "LLM_MAX_CONTEXT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SCENARIO_REPORT_LLM", "1")
    monkeypatch.setenv("SCENARIO_LLM_BASE_URL", "https://ainize.ai/v1")
    monkeypatch.setenv("SCENARIO_LLM_API_KEY", "test-key")
    monkeypatch.setenv("SCENARIO_LLM_MODELS", "Qwen3.8-Flash-Next, GLM-5.3-Flash")

    settings = Settings.from_env(env_dir=tmp_path)

    assert settings.llm_enabled is True
    assert settings.llm_base_url == "https://ainize.ai/v1"
    assert settings.llm_api_key == "test-key"
    assert settings.llm_models == ("Qwen3.8-Flash-Next", "GLM-5.3-Flash")
    assert settings.llm_json_models == settings.llm_models
    assert settings.llm_max_context == 10000


def test_chat_falls_back_to_next_model(settings):
    class FakeClient(LLMClient):
        async def chat_one(self, **kwargs):
            if kwargs["model"] == "bad-model":
                raise LLMError("temporary failure")
            return LLMResult(
                text="OK",
                model=kwargs["model"],
                base_url=self.settings.llm_base_url,
            )

    client = FakeClient(replace(settings, llm_models=("bad-model", "good-model")))
    result = asyncio.run(client.chat(system="system", user="user"))
    assert result.model == "good-model"
    assert result.text == "OK"


def test_json_chat_falls_back_after_invalid_json(settings):
    class FakeClient(LLMClient):
        async def chat_one(self, **kwargs):
            text = "not json" if kwargs["model"] == "bad-model" else '{"action":"finish"}'
            return LLMResult(
                text=text,
                model=kwargs["model"],
                base_url=self.settings.llm_base_url,
            )

    client = FakeClient(
        replace(settings, llm_json_models=("bad-model", "good-model"))
    )
    result = asyncio.run(
        client.chat(system="system", user="user", json_mode=True)
    )

    assert result.model == "good-model"
    assert result.text == '{"action":"finish"}'


def test_json_chat_uses_json_model_chain(settings):
    class FakeClient(LLMClient):
        def __init__(self, cfg):
            super().__init__(cfg)
            self.models = []

        async def chat_one(self, **kwargs):
            self.models.append(kwargs["model"])
            return LLMResult(
                text="{}",
                model=kwargs["model"],
                base_url=self.settings.llm_base_url,
            )

    client = FakeClient(
        replace(settings, llm_models=("report-model",), llm_json_models=("json-model",))
    )
    result = asyncio.run(client.chat(system="system", user="user", json_mode=True))

    assert client.models == ["json-model"]
    assert result.model == "json-model"


def test_json_chat_disables_reasoning_for_glm_and_qwen(settings, monkeypatch):
    payloads = []

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "{}"}}]}

    class FakeAsyncClient:
        def __init__(self, *, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, *, headers, json):
            payloads.append(json)
            return FakeResponse()

    monkeypatch.setattr("scenario_world.llm.httpx.AsyncClient", FakeAsyncClient)
    client = LLMClient(settings)
    for model in ("GLM-5.3-Flash", "Qwen3.8-Flash-Next"):
        asyncio.run(
            client.chat_one(
                model=model,
                system="system",
                user="user",
                temperature=0,
                max_tokens=800,
                json_mode=True,
            )
        )

    assert payloads[0]["reasoning_effort"] == "low"
    assert "chat_template_kwargs" not in payloads[0]
    assert payloads[1]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "reasoning_effort" not in payloads[1]


def test_extract_text_does_not_expose_reasoning():
    data = {"choices": [{"message": {"content": None, "reasoning": "hidden chain of thought"}}]}

    assert _extract_text(data) == ""


def test_extract_text_accepts_content_arrays():
    data = {"choices": [{"message": {"content": [{"text": "a"}, {"text": "b"}]}}]}
    assert _extract_text(data) == "ab"


def test_settings_autoloads_dotenv_without_overriding_shell(tmp_path, monkeypatch):
    for name in (
        "SCENARIO_REPORT_LLM",
        "SCENARIO_LLM_BASE_URL",
        "SCENARIO_LLM_API_KEY",
        "SCENARIO_LLM_MODELS",
    ):
        monkeypatch.delenv(name, raising=False)

    (tmp_path / ".env").write_text(
        "SCENARIO_REPORT_LLM=0\nSCENARIO_LLM_BASE_URL=https://from-dotenv/v1\nSCENARIO_LLM_API_KEY=dotenv-key\n",
        encoding="utf-8",
    )
    (tmp_path / ".env.local").write_text(
        "SCENARIO_REPORT_LLM=1\nSCENARIO_LLM_MODELS=local-model-a,local-model-b\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SCENARIO_LLM_API_KEY", "shell-key")

    settings = Settings.from_env(env_dir=tmp_path)

    assert settings.llm_enabled is True
    assert settings.llm_base_url == "https://from-dotenv/v1"
    assert settings.llm_api_key == "shell-key"
    assert settings.llm_models == ("local-model-a", "local-model-b")
