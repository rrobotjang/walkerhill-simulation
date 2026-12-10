"""Model backends.

MockBackend is a seeded oracle: it answers from the analytic model with an
optional temperature that injects noise. It exists so the harness runs at zero
API cost and so every branch of the pilot decision table can be exercised. Its
output is not evidence about real LLM behaviour.
"""
from __future__ import annotations

import json
import os
import random
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .contracts import Contract, Reply
from .ground_truth import arrival_book_prob
from .population import Persona


class Backend:
    """Interface a real model adapter must implement."""

    def reply(self, contract: Contract, persona: Persona, price: int) -> Reply:
        raise NotImplementedError


@dataclass
class MockBackend(Backend):
    temperature: float = 0.0
    seed: int = 7

    def __post_init__(self) -> None:
        if self.temperature < 0.0:
            raise ValueError("temperature must be non-negative")
        self._rng = random.Random(self.seed)

    def reply(self, contract: Contract, persona: Persona, price: int) -> Reply:
        truth = arrival_book_prob(price, rho=persona.rho)
        if self.temperature > 0.0:
            truth = _clip(truth + self._rng.gauss(0.0, self.temperature))
        if contract is Contract.NUMERIC:
            return Reply(contract, probability=truth)
        accepted = persona.quantile < truth
        reason = None
        if contract is Contract.REASONED:
            reason = "value" if accepted else "price"
        return Reply(contract, accepted=accepted, reason=reason)


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


class LLMBackend(Backend):
    """OpenAI-compatible model adapter with an explicit per-instance call budget.

    See experiment-design-v1 section 7 for the pilot budget before enabling.
    """

    def __init__(
        self,
        model: str,
        api_key_env: str = "OPENAI_API_KEY",
        base_url: str | None = None,
        base_url_env: str = "OPENAI_BASE_URL",
        max_calls: int = 50,
        timeout: float = 120.0,
        transport: Callable[[str, Mapping[str, str], Mapping[str, object], float], Mapping[str, object]] | None = None,
    ) -> None:
        self.model = model
        self.api_key_env = api_key_env
        self.base_url = base_url
        self.base_url_env = base_url_env
        self.max_calls = max_calls
        self.timeout = timeout
        self._transport = transport or _post_json
        self.calls = 0

    def _resolve_credentials(self) -> tuple[str, str]:
        api_key = os.environ.get(self.api_key_env, "").strip()
        if not api_key:
            raise RuntimeError(
                f"missing API key in env var {self.api_key_env!r} for model {self.model!r}"
            )
        base_url = (
            self.base_url
            or os.environ.get(self.base_url_env)
            or "https://api.openai.com/v1"
        ).rstrip("/")
        return base_url, api_key

    def reply(self, contract: Contract, persona: Persona, price: int) -> Reply:
        if self.calls >= self.max_calls:
            raise RuntimeError(f"pilot call budget exceeded ({self.calls}/{self.max_calls})")
        base_url, api_key = self._resolve_credentials()
        payload = {
            "model": self.model,
            "temperature": 0.0,
            "messages": [
                {
                    "role": "system",
                    "content": "Respond with valid JSON only. Do not include any extra text.",
                },
                {"role": "user", "content": _build_prompt(contract, persona, price)},
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        self.calls += 1
        data = self._transport(f"{base_url}/chat/completions", headers, payload, self.timeout)
        return _parse_reply(contract, data)


def _build_prompt(contract: Contract, persona: Persona, price: int) -> str:
    base = (
        f"Persona index={persona.index}, quantile={persona.quantile:.4f}, "
        f"price_sensitivity_rho={persona.rho:.6f}. Offered price={price} KRW."
    )
    if contract is Contract.NUMERIC:
        return base + ' Output JSON: {"probability": <float in [0, 1]>}.'
    if contract is Contract.BINARY:
        return base + ' Output JSON: {"accepted": <true|false>}.'
    return base + ' Output JSON: {"accepted": <true|false>, "reason": "<short reason>"}.'


def _parse_reply(contract: Contract, data: Mapping[str, object]) -> Reply:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("LLM response missing choices")
    message = choices[0].get("message") if isinstance(choices[0], Mapping) else None
    content = message.get("content") if isinstance(message, Mapping) else None
    if not isinstance(content, str) or not content.strip():
        raise ValueError("LLM response missing message content")
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.DOTALL)
    parsed = json.loads(text)
    if contract is Contract.NUMERIC:
        return Reply(contract, probability=_clip(float(parsed["probability"])))
    accepted = bool(parsed["accepted"])
    reason = str(parsed["reason"]) if contract is Contract.REASONED and "reason" in parsed else None
    return Reply(contract, accepted=accepted, reason=reason)


def _post_json(
    url: str, headers: Mapping[str, str], payload: Mapping[str, object], timeout: float
) -> Mapping[str, object]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=dict(headers),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM HTTP {exc.code}: {body[:300]}") from exc
