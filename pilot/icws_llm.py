"""Provider adapter for the batched decision call (Algorithm 1 phase 3).

Speaks the OpenAI-compatible chat-completions protocol, which is what Moonshot's
Kimi endpoint, vLLM, and most hosted gateways expose. Only the standard library
is used so the pilot has no runtime dependency beyond Python itself.

Prompt caching. ``icws_prompt.build_stable_prefix`` returns a byte-identical
string on every call and is placed first, so a provider that caches long shared
prefixes (Kimi context caching, OpenAI automatic caching) bills it once and
reuses it for every day of every replication. ``Usage.cache_hit_rate`` reports
what the provider actually reported, never an estimate.

Budget. ``max_calls`` is a hard stop. The pilot aborts before the call that
would exceed it rather than after, so a runaway replication cannot spend money
silently.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

# Ollama Cloud, OpenAI-compatible surface. Direct cloud access needs a key and
# no local server; https://ollama.com/api is the native surface.
DEFAULT_BASE_URL = "https://ollama.com/v1"

# Kimi K3.1 Pro on Ollama Cloud. Cache is keyed on the model and the reasoning
# effort, so both must be fixed before the first call of a run. The model card
# reports "temperature": false and "structuredOutput": false, so both are off
# by default here: sending either one is a 400 waiting to happen.
DEFAULT_MODEL = "kimi-k3.1-pro:cloud"
DEFAULT_REASONING_EFFORT = "low"

# PAPER: the case study runs GPT-4o at temperature 0.7. Kept as the default for
# any substituted model so the comparison stays behavioural, not tuned.
DEFAULT_TEMPERATURE = 0.7


class ProviderError(RuntimeError):
    """The provider failed in a way that retries did not fix."""


class ConfigError(RuntimeError):
    """The environment does not describe a usable provider."""


class BudgetExceeded(RuntimeError):
    """The next call would exceed the approved call budget."""


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    api_key: str
    model: str
    temperature: float | None = None
    max_tokens: int = 4096
    reasoning_effort: str | None = DEFAULT_REASONING_EFFORT
    timeout: float = 120.0
    max_retries: int = 3
    json_mode: bool = False
    debug_usage: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ProviderConfig":
        source = os.environ if env is None else env
        api_key = (source.get("ICWS_API_KEY") or source.get("OLLAMA_API_KEY") or "").strip()
        if not api_key:
            raise ConfigError(
                "no API key found; set OLLAMA_API_KEY for Ollama Cloud "
                "(or ICWS_API_KEY for another gateway)"
            )
        model = (source.get("ICWS_MODEL") or DEFAULT_MODEL).strip()
        base_url = (source.get("ICWS_BASE_URL") or DEFAULT_BASE_URL).strip()
        effort = (source.get("ICWS_REASONING_EFFORT") or DEFAULT_REASONING_EFFORT).strip()
        return cls(
            base_url=base_url,
            api_key=api_key,
            model=model,
            temperature=(
                float(source["ICWS_TEMPERATURE"]) if source.get("ICWS_TEMPERATURE") else None
            ),
            max_tokens=int(source.get("ICWS_MAX_TOKENS") or 4096),
            reasoning_effort=effort if effort.lower() not in ("", "none", "off") else None,
            timeout=float(source.get("ICWS_TIMEOUT") or 120.0),
            max_retries=int(source.get("ICWS_MAX_RETRIES") or 3),
            json_mode=(source.get("ICWS_JSON_MODE") or "0") not in ("0", "false", "no"),
            debug_usage=(source.get("ICWS_DEBUG_USAGE") or "0") not in ("0", "false", "no"),
        )


@dataclass
class Usage:
    """What the provider reported. Never inferred from string lengths."""

    calls: int = 0
    retries: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0

    @property
    def cache_hit_rate(self) -> float:
        return self.cached_tokens / self.prompt_tokens if self.prompt_tokens else 0.0

    def record(self, payload: Mapping[str, object]) -> None:
        self.prompt_tokens += int(payload.get("prompt_tokens") or 0)
        self.completion_tokens += int(payload.get("completion_tokens") or 0)
        details = payload.get("prompt_tokens_details")
        cached = None
        if isinstance(details, Mapping):
            cached = details.get("cached_tokens")
        if cached is None:
            cached = payload.get("cached_tokens")
        if cached is None:
            cached = payload.get("cache_read_input_tokens")
        self.cached_tokens += int(cached or 0)

    def summary(self) -> str:
        return (
            f"calls {self.calls} (retries {self.retries}), "
            f"prompt {self.prompt_tokens} tok, cached {self.cached_tokens} tok "
            f"({self.cache_hit_rate * 100:.1f}%), completion {self.completion_tokens} tok"
        )


# url, headers, body, timeout -> (status, body bytes)
Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


def http_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


@dataclass
class ChatClient:
    config: ProviderConfig
    transport: Transport = http_transport
    sleeper: Callable[[float], None] = time.sleep
    usage: Usage = field(default_factory=Usage)
    max_calls: int | None = None

    def complete(self, prompt: str) -> str:
        if self.max_calls is not None and self.usage.calls >= self.max_calls:
            raise BudgetExceeded(
                f"call budget of {self.max_calls} reached after {self.usage.calls} calls"
            )
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.config.api_key}",
        }
        body: dict[str, object] = {
            "model": self.config.model,
            "max_tokens": self.config.max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if self.config.temperature is not None:
            body["temperature"] = self.config.temperature
        if self.config.reasoning_effort:
            body["reasoning_effort"] = self.config.reasoning_effort
        if self.config.json_mode:
            body["response_format"] = {"type": "json_object"}
        encoded = json.dumps(body).encode("utf-8")

        last_error: str = "no attempt made"
        for attempt in range(self.config.max_retries + 1):
            if attempt:
                self.usage.retries += 1
                self.sleeper(min(2.0**attempt, 8.0))
            self.usage.calls += 1
            try:
                status, raw = self.transport(url, headers, encoded, self.config.timeout)
            except OSError as error:
                last_error = f"{type(error).__name__}: {error}"
                continue
            if status == 200:
                try:
                    return self._extract(raw)
                except ProviderError as error:
                    last_error = str(error)
                    continue
            snippet = raw[:200].decode("utf-8", "replace")
            last_error = f"HTTP {status}: {snippet}"
            if status == 429 or 500 <= status < 600:
                continue
            if status == 404:
                raise ProviderError(
                    f"{last_error}; on Ollama Cloud the cloud id is "
                    f"kimi-k3.1-pro:cloud at https://ollama.com/v1 "
                    f"(the untagged id kimi-k3.1-pro is the local-library name)"
                )
            raise ProviderError(last_error)
        raise ProviderError(f"retries exhausted, last error {last_error}")

    def _extract(self, raw: bytes) -> str:
        try:
            payload = json.loads(raw.decode("utf-8"))
            content = payload["choices"][0]["message"]["content"]
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError) as error:
            raise ProviderError(f"malformed provider envelope: {error}") from error
        usage = payload.get("usage")
        if isinstance(usage, Mapping):
            if self.config.debug_usage:
                print(f"RAW_USAGE={json.dumps(usage, ensure_ascii=False)}", file=sys.stderr)
            self.usage.record(usage)
        if not isinstance(content, str):
            raise ProviderError("provider returned no string content")
        return content
