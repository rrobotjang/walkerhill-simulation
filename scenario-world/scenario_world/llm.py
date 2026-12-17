from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when every configured chat model fails."""


@dataclass(frozen=True, slots=True)
class LLMResult:
    text: str
    model: str
    base_url: str


class LLMClient:
    """Small OpenAI-compatible chat client with an ordered model fallback chain."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def chat(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.2,
        max_tokens: int = 1800,
        json_mode: bool = False,
    ) -> LLMResult:
        failures: list[str] = []
        models = self.settings.llm_json_models if json_mode else self.settings.llm_models
        for model in models:
            try:
                result = await self.chat_one(
                    model=model,
                    system=system,
                    user=user,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    json_mode=json_mode,
                )
                if json_mode:
                    value = json.loads(result.text)
                    if not isinstance(value, dict):
                        raise ValueError("JSON response must be an object")
                return result
            except Exception as exc:
                failures.append(f"{model}: {type(exc).__name__}: {exc}")
                logger.info("LLM model %s failed: %s", model, exc)
        raise LLMError("all chat models failed; " + " | ".join(failures))

    async def chat_one(
        self,
        *,
        model: str,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> LLMResult:
        max_tokens = min(max_tokens, self.settings.llm_max_context)
        attempts = ((True, False), (False, True)) if json_mode else ((False, False),)
        last_error: Exception | None = None

        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        url = f"{self.settings.llm_base_url}/chat/completions"

        for use_format, force_json in attempts:
            system_text = system
            if force_json:
                system_text += (
                    "\n\nKeep the response concise. Respond with valid JSON only. "
                    "No markdown fences, no prose."
                )
            payload: dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_text},
                    {"role": "user", "content": user},
                ],
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            }
            if json_mode:
                normalized_model = model.casefold()
                if "qwen" in normalized_model:
                    payload["chat_template_kwargs"] = {"enable_thinking": False}
                elif "glm" in normalized_model:
                    payload["reasoning_effort"] = "low"
            if use_format:
                payload["response_format"] = {"type": "json_object"}

            try:
                async with httpx.AsyncClient(timeout=self.settings.llm_timeout_s) as client:
                    response = await client.post(url, headers=headers, json=payload)
                if response.status_code == 400 and use_format:
                    last_error = LLMError(f"{model} rejected response_format")
                    continue
                response.raise_for_status()
                data = response.json()
            except Exception as exc:
                last_error = exc
                continue

            text = _extract_text(data)
            if text:
                return LLMResult(text=text, model=model, base_url=self.settings.llm_base_url)
            last_error = LLMError(f"{model} returned an empty chat message")

        raise last_error or LLMError(f"{model} returned no usable text")


def _extract_text(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        text = content.strip()
    elif isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        text = "".join(parts).strip()
    else:
        text = ""
    if not text:
        return ""
    return re.sub(r"<think>[\s\S]*?</think>", "", text).strip()
