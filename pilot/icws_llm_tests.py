"""Tests for the provider adapter and the cacheable prompt layout.

No test touches the network: every client is built with an injected transport.
"""
from __future__ import annotations

import contextlib
import io
import json
import random
import unittest
from dataclasses import replace

from .icws_agents import build_agents
from .icws_backend import LLMBackend
from .icws_env import (
    CATEGORY_CODES,
    COMPETITOR_PRICE,
    Inventory,
    StaticPolicy,
    reference_prices,
)
from .icws_llm import (
    BudgetExceeded,
    ChatClient,
    ConfigError,
    ProviderConfig,
    ProviderError,
    Usage,
)
from .icws_env import DynamicPolicy
from .icws_prompt import DayContext, build_day_suffix, build_prompt, build_stable_prefix
from .icws_sim import compare


def _ok(content: str, usage: dict | None = None) -> tuple[int, bytes]:
    payload = {"choices": [{"message": {"content": content}}], "usage": usage or {}}
    return 200, json.dumps(payload).encode()


def _error(status: int) -> tuple[int, bytes]:
    return status, b'{"error": "boom"}'


def _config(**overrides) -> ProviderConfig:
    base = {
        "base_url": "http://example.invalid/v1",
        "api_key": "test-key",
        "model": "test-model",
    }
    base.update(overrides)
    return ProviderConfig(**base)


def _client(responses, max_calls=None):
    sent: list[dict] = []

    def transport(url, headers, body, timeout):
        sent.append(json.loads(body.decode()))
        return responses[min(len(sent) - 1, len(responses) - 1)]

    client = ChatClient(
        config=_config(),
        transport=transport,
        sleeper=lambda _seconds: None,
        max_calls=max_calls,
    )
    return client, sent


def _context(agents):
    inventory = Inventory()
    policy = StaticPolicy()
    return DayContext(
        day=1,
        prices={code: policy.price(code, inventory.ratio(code)) for code in CATEGORY_CODES},
        competitor_prices=dict(COMPETITOR_PRICE),
        reference_prices=reference_prices(),
        categories=CATEGORY_CODES,
        agents=tuple(agents),
        availability={agent.index: CATEGORY_CODES for agent in agents},
    )


class PromptLayoutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.agents = build_agents(random.Random(31))[:4]
        cls.first = _context(cls.agents)
        later_agents = build_agents(random.Random(32))[:4]
        cls.second = DayContext(
            day=17,
            prices=cls.first.prices,
            competitor_prices=cls.first.competitor_prices,
            reference_prices=cls.first.reference_prices,
            categories=CATEGORY_CODES,
            agents=tuple(later_agents),
            availability={agent.index: CATEGORY_CODES for agent in later_agents},
        )

    def test_prefix_is_byte_identical_across_days(self) -> None:
        self.assertEqual(build_stable_prefix(), build_stable_prefix())

    def test_prefix_is_the_head_of_the_full_prompt(self) -> None:
        self.assertTrue(build_prompt(self.first).startswith(build_stable_prefix()))

    def test_suffix_changes_with_the_day(self) -> None:
        self.assertNotEqual(build_day_suffix(self.first), build_day_suffix(self.second))
        self.assertIn('"day": 17', build_day_suffix(self.second))

    def test_prefix_is_large_enough_for_provider_caching(self) -> None:
        # OpenAI-style automatic caching needs roughly 1024 tokens; four
        # characters per token is the conservative estimate.
        self.assertGreater(len(build_stable_prefix()), 4096)

    def test_prefix_holds_no_day_specific_value(self) -> None:
        self.assertNotIn('"day"', build_stable_prefix())
        self.assertNotIn("nightly_prices", build_stable_prefix())


class ChatClientTest(unittest.TestCase):
    def test_retries_transient_failure_then_succeeds(self) -> None:
        client, sent = _client([_error(500), _ok('[{"agent_id": 0, "choice": null}]')])
        self.assertIn("agent_id", client.complete("prompt"))
        self.assertEqual(len(sent), 2)
        self.assertEqual(client.usage.retries, 1)

    def test_retries_malformed_envelope(self) -> None:
        client, sent = _client([(200, b"not json"), _ok("[]")])
        self.assertEqual(client.complete("prompt"), "[]")
        self.assertEqual(len(sent), 2)

    def test_client_error_is_not_retried(self) -> None:
        client, sent = _client([_error(400)])
        with self.assertRaises(ProviderError):
            client.complete("prompt")
        self.assertEqual(len(sent), 1)

    def test_budget_guard_stops_before_the_call(self) -> None:
        client, sent = _client([_ok("[]")], max_calls=1)
        client.complete("prompt")
        with self.assertRaises(BudgetExceeded):
            client.complete("prompt")
        self.assertEqual(len(sent), 1)

    def test_request_omits_unsupported_fields_by_default(self) -> None:
        # kimi-k3.1-pro reports temperature=false and structuredOutput=false.
        client, sent = _client([_ok("[]")])
        client.complete("prompt")
        self.assertEqual(sent[0]["model"], "test-model")
        self.assertNotIn("temperature", sent[0])
        self.assertNotIn("response_format", sent[0])
        self.assertEqual(sent[0]["reasoning_effort"], "low")
        self.assertEqual(sent[0]["messages"][0]["content"], "prompt")

    def test_optional_fields_are_sent_when_configured(self) -> None:
        client, sent = _client([_ok("[]")])
        client.config = _config(temperature=0.7, json_mode=True)
        client.complete("prompt")
        self.assertEqual(sent[0]["temperature"], 0.7)
        self.assertEqual(sent[0]["response_format"], {"type": "json_object"})

    def test_reasoning_effort_can_be_omitted(self) -> None:
        client, sent = _client([_ok("[]")])
        client.config = _config(reasoning_effort=None)
        client.complete("prompt")
        self.assertNotIn("reasoning_effort", sent[0])


class UsageTest(unittest.TestCase):
    def test_reads_openai_cached_token_shape(self) -> None:
        usage = Usage()
        usage.record(
            {
                "prompt_tokens": 1000,
                "completion_tokens": 50,
                "prompt_tokens_details": {"cached_tokens": 800},
            }
        )
        self.assertEqual(usage.cached_tokens, 800)
        self.assertAlmostEqual(usage.cache_hit_rate, 0.8)

    def test_reads_top_level_cached_token_shape(self) -> None:
        usage = Usage()
        usage.record({"prompt_tokens": 500, "completion_tokens": 10, "cached_tokens": 500})
        self.assertAlmostEqual(usage.cache_hit_rate, 1.0)

    def test_reads_anthropic_style_cache_read_field(self) -> None:
        usage = Usage()
        usage.record({"prompt_tokens": 900, "cache_read_input_tokens": 900})
        self.assertAlmostEqual(usage.cache_hit_rate, 1.0)

    def test_missing_usage_is_not_an_error(self) -> None:
        usage = Usage()
        usage.record({})
        self.assertEqual(usage.prompt_tokens, 0)
        self.assertEqual(usage.cache_hit_rate, 0.0)


class ConfigTest(unittest.TestCase):
    def test_missing_api_key_is_reported(self) -> None:
        with self.assertRaises(ConfigError):
            ProviderConfig.from_env({"ICWS_MODEL": "kimi-k3.1-pro"})

    def test_icws_api_key_is_accepted_as_alias(self) -> None:
        self.assertEqual(ProviderConfig.from_env({"ICWS_API_KEY": "k"}).api_key, "k")

    def test_model_defaults_to_ollama_cloud(self) -> None:
        config = ProviderConfig.from_env({"OLLAMA_API_KEY": "k"})
        self.assertEqual(config.model, "kimi-k3.1-pro:cloud")
        self.assertEqual(config.reasoning_effort, "low")
        self.assertEqual(config.base_url, "https://ollama.com/v1")
        self.assertIsNone(config.temperature)
        self.assertFalse(config.json_mode)

    def test_env_overrides_are_applied(self) -> None:
        config = ProviderConfig.from_env(
            {
                "ICWS_API_KEY": "k",
                "ICWS_MODEL": "kimi-k3-pro",
                "ICWS_BASE_URL": "https://api.example/v1",
                "ICWS_TEMPERATURE": "0.4",
                "ICWS_JSON_MODE": "0",
            }
        )
        self.assertEqual(config.model, "kimi-k3-pro")
        self.assertEqual(config.base_url, "https://api.example/v1")
        self.assertAlmostEqual(config.temperature, 0.4)
        self.assertFalse(config.json_mode)


class LLMBackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.agents = build_agents(random.Random(33))[:3]
        cls.context = _context(cls.agents)

    def test_parses_a_valid_batch(self) -> None:
        content = json.dumps(
            [
                {"agent_id": agent.index, "choice": "C04", "reason": "cheap"}
                for agent in self.agents
            ]
        )
        client, _ = _client([_ok(content)])
        decisions, invalid = LLMBackend(client=client).decide(self.context, random.Random(1))
        self.assertEqual(invalid, 0)
        self.assertTrue(all(decision.category == "C04" for decision in decisions))

    def test_invalid_json_falls_back_to_no_booking(self) -> None:
        client, _ = _client([_ok("I cannot help with that")])
        decisions, invalid = LLMBackend(client=client).decide(self.context, random.Random(1))
        self.assertEqual(invalid, len(self.agents))
        self.assertTrue(all(decision.category is None for decision in decisions))

    def test_unknown_category_is_rejected(self) -> None:
        content = json.dumps([{"agent_id": self.agents[0].index, "choice": "C99"}])
        client, _ = _client([_ok(content)])
        decisions, invalid = LLMBackend(client=client).decide(self.context, random.Random(1))
        self.assertGreaterEqual(invalid, 1)
        self.assertIsNone(decisions[0].category)

    def test_usage_is_accumulated_across_calls(self) -> None:
        client, _ = _client([_ok("[]", {"prompt_tokens": 1200, "cached_tokens": 1100})])
        backend = LLMBackend(client=client)
        backend.decide(self.context, random.Random(1))
        backend.decide(self.context, random.Random(2))
        self.assertEqual(client.usage.calls, 2)
        self.assertEqual(client.usage.prompt_tokens, 2400)
        self.assertAlmostEqual(client.usage.cache_hit_rate, 1100 / 1200)


class EndToEndTest(unittest.TestCase):
    def test_comparison_runs_through_injected_provider(self) -> None:
        """Prompt -> response -> parse -> booking, with no network."""

        def transport(url, headers, body, timeout):
            prompt = json.loads(body.decode())["messages"][0]["content"]
            customers = next(
                line for line in prompt.splitlines() if line.startswith("CUSTOMERS=")
            )
            agents = json.loads(customers[len("CUSTOMERS="):])
            content = json.dumps(
                [
                    {"agent_id": agent["agent_id"], "choice": "C04", "reason": "test"}
                    for agent in agents
                ]
            )
            return _ok(content, {"prompt_tokens": 1500, "cached_tokens": 1294})

        client = ChatClient(
            config=_config(),
            transport=transport,
            sleeper=lambda _seconds: None,
            max_calls=100,
        )
        payload = compare(
            StaticPolicy(), DynamicPolicy(), reps=1, seed=5,
            backend=LLMBackend(client=client), decision_passes=1,
        )
        self.assertEqual(payload["replications"], 1)
        self.assertGreater(client.usage.calls, 0)
        self.assertGreater(client.usage.cached_tokens, 0)
        self.assertIn("result_2", payload)


class PromptVariantTest(unittest.TestCase):
    def test_paper_variant_is_the_default_prefix(self) -> None:
        self.assertEqual(build_stable_prefix(), build_stable_prefix("paper"))

    def test_outside_option_adds_the_decline_clause(self) -> None:
        paper = build_stable_prefix("paper")
        variant = build_stable_prefix("outside_option")
        self.assertTrue(variant.startswith(paper))
        self.assertIn("may decline to book", variant)
        self.assertNotIn("may decline to book", paper)

    def test_unknown_variant_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            build_stable_prefix("nope")

    def test_variant_prefix_stays_byte_identical_across_days(self) -> None:
        self.assertEqual(
            build_stable_prefix("outside_option"), build_stable_prefix("outside_option")
        )


class DebugUsageTest(unittest.TestCase):
    def test_from_env_can_force_debug_usage(self) -> None:
        backend = LLMBackend.from_env(env={"OLLAMA_API_KEY": "k"}, debug_usage=True)
        self.assertTrue(backend.client.config.debug_usage)

    def test_from_env_leaves_debug_usage_off_by_default(self) -> None:
        backend = LLMBackend.from_env(env={"OLLAMA_API_KEY": "k"})
        self.assertFalse(backend.client.config.debug_usage)

    def test_debug_usage_prints_the_raw_payload(self) -> None:
        client, _ = _client([_ok('[{"agent_id": 0, "choice": null}]', {"prompt_tokens": 7})])
        client.config = replace(client.config, debug_usage=True)
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer):
            client.complete("hi")
        self.assertIn("RAW_USAGE=", buffer.getvalue())
        self.assertIn('"prompt_tokens": 7', buffer.getvalue())

    def test_quiet_by_default(self) -> None:
        client, _ = _client([_ok('[{"agent_id": 0, "choice": null}]', {"prompt_tokens": 7})])
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer):
            client.complete("hi")
        self.assertEqual("", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
