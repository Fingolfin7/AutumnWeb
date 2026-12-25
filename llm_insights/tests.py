import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import requests
from anthropic import AsyncAnthropic
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone
from openai import AsyncOpenAI

from llm_insights.base_handler import BaseLLMHandler
from llm_insights.claude_handler import ClaudeHandler
from llm_insights.gemini_handler import GeminiHandler
from llm_insights.llm_handlers import get_llm_handler
from llm_insights.models import LLMChat
from llm_insights.openai_handler import OpenAIHandler
from llm_insights.services import handlers as insight_handlers
from llm_insights.services.analysis import perform_llm_analysis_stream
from llm_insights.services.chats import (
    fallback_chat_title,
    group_chats_by_recency,
    save_partial_stream_messages,
)


class InsightsViewProviderModelsTests(TestCase):
    """Model and reasoning-effort choices (llm_insights.services.handlers)."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="llm-user", password="test-pass-123"
        )

    def test_gemini_models_require_a_profile_api_key(self):
        self.assertNotIn("gemini", insight_handlers.provider_models(self.user))

        self.user.profile.set_api_key("gemini", "test-gemini-key")
        self.user.profile.save()

        self.assertTrue(insight_handlers.provider_models(self.user)["gemini"])

    def test_openai_is_the_default_provider_and_model_when_available(self):
        self.user.profile.set_api_key("openai", "test-openai-key")
        self.user.profile.save()

        provider_models = insight_handlers.provider_models(self.user)

        self.assertEqual(
            insight_handlers.validate_selection(provider_models, None, None),
            ("openai", "gpt-6-luna"),
        )

    def test_options_expose_current_models_and_sol_max_effort(self):
        self.user.profile.ai_features_enabled = True
        for provider in ("openai", "claude"):
            self.user.profile.set_api_key(provider, "test-key")
        self.user.profile.save()
        self.client.force_login(self.user)

        response = self.client.get("/api/v2/insights/options/")

        self.assertEqual(response.status_code, 200)
        providers = {p["provider"]: p["models"] for p in response.json()["providers"]}
        sol = next(m for m in providers["openai"] if m["value"] == "gpt-6.1-sol")
        self.assertEqual(sol["reasoning_efforts"], ["low", "medium", "high", "xhigh", "max"])
        self.assertEqual(
            [(m["value"], m["label"]) for m in providers["claude"]],
            [
                ("claude-haiku-5-5", "Claude Haiku 5.5"),
                ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
                ("claude-opus-5-5", "Claude Opus 5.5"),
                ("claude-fable-5-2", "Claude Fable 5.2"),
            ],
        )

    def test_saved_models_follow_replacements(self):
        for provider in ("openai", "gemini", "claude"):
            self.user.profile.set_api_key(provider, "test-key")
        self.user.profile.save()
        models = insight_handlers.provider_models(self.user)
        for provider, old, new in (
            ("openai", "gpt-6-sol", "gpt-6.1-sol"),
            ("openai", "gpt-5.6-sol", "gpt-6.1-sol"),
            ("openai", "gpt-5.6", "gpt-6.1-sol"),
            ("openai", "gpt-5.6-terra", "gpt-6.1-terra"),
            ("openai", "gpt-5.5", "gpt-6.2-sol"),
            ("gemini", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"),
            ("gemini", "gemini-3.1-pro-preview", "gemini-4-carbon"),
            ("claude", "claude-haiku-4-5", "claude-haiku-5-5"),
            ("claude", "claude-sonnet-5", "claude-sonnet-5-5"),
            ("claude", "claude-opus-5", "claude-opus-5-5"),
            ("claude", "claude-fable-5", "claude-fable-5-2"),
            ("claude", "claude-fable-5-1", "claude-fable-5-2"),
        ):
            with self.subTest(model=old):
                self.assertEqual(insight_handlers.validate_selection(models, provider, old), (provider, new))
        self.assertEqual(insight_handlers.validate_reasoning_effort("openai", "max"), "max")
        self.assertEqual(insight_handlers.validate_selection(models, "openai", "gpt-6.3-astra"), ("openai", "gpt-6.3-astra"))
        self.assertEqual(insight_handlers.validate_reasoning_effort("openai", "minimal"), "high")


class ClaudeOutputLimitTests(SimpleTestCase):
    def test_current_models_use_their_output_ceiling(self):
        for model in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"):
            with self.subTest(model=model):
                handler = ClaudeHandler(model=model, api_key="test-key")
                self.assertEqual(handler._max_tokens(), 128000)


class InsightsAccessApiTests(TestCase):
    def _user(self, name, *, ai=True, key=True):
        user = User.objects.create_user(username=name, email=f"{name}@example.com", password="test-pass-123")
        user.profile.ai_features_enabled = ai
        if key:
            user.profile.set_api_key("gemini", "test-gemini-key")
        user.profile.save()
        return user

    def test_access_is_refused_when_ai_features_are_disabled(self):
        self.client.force_login(self._user("noai", ai=False))
        for path in ("/api/v2/insights/chats/", "/api/v2/insights/options/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)

    def test_access_is_refused_without_provider_credentials(self):
        self.client.force_login(self._user("nokey", key=False))
        self.assertEqual(self.client.get("/api/v2/insights/chats/").status_code, 403)

    def test_another_users_chat_is_not_found(self):
        owner = self._user("owner")
        chat = LLMChat.objects.create(user=owner, title="Private", model="gemini:gemini-3.5-flash-lite")
        self.client.force_login(self._user("intruder"))
        self.assertEqual(self.client.get(f"/api/v2/insights/chats/{chat.id}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/v2/insights/chats/{chat.id}").status_code, 404)
        self.assertTrue(LLMChat.objects.filter(pk=chat.pk).exists())

    def test_a_question_that_cannot_start_is_logged_once(self):
        self.client.force_login(self._user("asker"))
        for error, level in ((KeyError("SECRET"), "ERROR"), (requests.Timeout("SECRET"), "WARNING")):
            with self.subTest(level=level), patch(
                "llm_insights.services.streaming._prepare_stream_context", side_effect=error
            ), self.assertLogs("llm_insights", "WARNING") as logs, self.assertNoLogs("django.request", "WARNING"):
                response = self.client.post("/api/v2/insights/stream/", {"message": "SECRET"})
                self.assertEqual(response.status_code, 500)
                self.assertEqual([r.levelname for r in logs.records], [level])
                self.assertNotIn("SECRET", logs.output[0])


class GetLlmHandlerTests(SimpleTestCase):
    def test_routes_gemini_models_to_gemini_handler(self):
        handler = get_llm_handler(
            "gemini-test-model", api_keys={"gemini": "test-gemini-key"}
        )

        self.assertIsInstance(handler, GeminiHandler)
        self.assertEqual(handler.model, "gemini-test-model")

    def test_routes_gpt_models_to_openai_handler(self):
        handler = get_llm_handler(
            "gpt-test-model",
            api_keys={"openai": "test-openai-key"},
            reasoning_effort="high",
        )

        self.assertIsInstance(handler, OpenAIHandler)
        self.assertEqual(handler.model, "gpt-test-model")
        self.assertEqual(handler.reasoning_effort, "high")
        self.assertEqual(handler.auth_mode, OpenAIHandler.AUTH_API)

    def test_routes_gpt_models_to_openai_handler_with_codex_auth_mode(self):
        handler = get_llm_handler(
            "gpt-5.5",
            api_keys={"openai_chatgpt": "test-chatgpt-token"},
            reasoning_effort="medium",
        )

        self.assertIsInstance(handler, OpenAIHandler)
        self.assertEqual(handler.model, "gpt-5.5")
        self.assertEqual(handler.auth_mode, OpenAIHandler.AUTH_CODEX)


class ServerKeyTests(SimpleTestCase):
    """AI features run on each user's own credentials, never a key in the server's environment."""

    SERVER_KEYS = {
        "GEMINI_API_KEY": "server-key",
        "OPENAI_API_KEY": "server-key",
        "ANTHROPIC_API_KEY": "server-key",
    }

    def test_handlers_refuse_to_run_without_the_users_key(self):
        with patch.dict("os.environ", self.SERVER_KEYS):
            for build in (GeminiHandler, ClaudeHandler, lambda: OpenAIHandler()._api_client()):
                with self.assertRaisesRegex(RuntimeError, "not configured"):
                    build()

    def test_a_server_key_offers_no_models(self):
        user = SimpleNamespace(
            profile=SimpleNamespace(
                openai_api_key_enc=None, openai_chatgpt_token_enc=None,
                gemini_api_key_enc=None, claude_api_key_enc=None,
            )
        )
        with patch.dict("os.environ", self.SERVER_KEYS):
            self.assertEqual(insight_handlers.provider_models(user), {})
            self.assertEqual(insight_handlers.openai_connection_source(user), "")


PAYLOAD = "SESSION-PAYLOAD-MARKER"


class ClaudeHandlerRequestShapeTests(SimpleTestCase):
    def build_handler(self):
        handler = ClaudeHandler(model="claude-sonnet-5", api_key="test-key")
        handler.username = "kuda"
        handler.session_data = PAYLOAD
        return handler

    def test_session_payload_rides_in_system_with_a_cache_breakpoint(self):
        handler = self.build_handler()

        system = handler._system_param(handler._active_system_text())

        self.assertEqual(len(system), 1)
        self.assertIn(PAYLOAD, system[0]["text"])
        self.assertEqual(system[0]["cache_control"], {"type": "ephemeral"})


class OpenAIMessageAssemblyTests(SimpleTestCase):
    def build_resumed_handler(self):
        """A handler as the view builds it on turn 4, with history loaded from
        the database holding two system snapshots — the original, and the one
        written by a filter change."""
        handler = OpenAIHandler(model="gpt-6-luna", api_key="test-key")
        handler.session_data = PAYLOAD
        handler.set_conversation_history(
            [
                {"role": "system", "content": "instructions\nSTALE-PAYLOAD"},
                {"role": "user", "content": "first question"},
                {"role": "assistant", "content": "first answer"},
                {"role": "system", "content": f"instructions\n{PAYLOAD}"},
                {"role": "user", "content": "second question"},
                {"role": "assistant", "content": "second answer"},
            ]
        )
        return handler

    def test_only_the_current_system_message_is_sent(self):
        # Regression: every filter change appended another system turn holding a
        # full payload, and all of them were replayed.
        handler = self.build_resumed_handler()

        self.assertEqual(
            [m["role"] for m in handler._messages("follow-up")],
            ["user", "assistant", "user", "assistant", "user"],
        )
        system_text = handler._active_system_text()
        self.assertNotIn("STALE-PAYLOAD", system_text)
        self.assertEqual(system_text.count(PAYLOAD), 1)


class CachedTokenAccountingTests(SimpleTestCase):
    def test_anthropic_prompt_total_includes_cache_reads_and_writes(self):
        # Anthropic's input_tokens is the uncached remainder, so the three
        # fields have to be summed to get the real prompt size.
        usage = ClaudeHandler._usage_from_response(
            SimpleNamespace(
                usage=SimpleNamespace(
                    input_tokens=300,
                    cache_read_input_tokens=4000,
                    cache_creation_input_tokens=700,
                    output_tokens=50,
                )
            )
        )

        self.assertEqual(usage, {"prompt": 5000, "response": 50, "cached": 4000})

    def test_openai_cached_tokens_are_part_of_the_prompt_total(self):
        usage = OpenAIHandler._usage_from_response(
            SimpleNamespace(
                usage=SimpleNamespace(
                    input_tokens=2000,
                    output_tokens=40,
                    input_tokens_details=SimpleNamespace(cached_tokens=1792),
                )
            )
        )
        self.assertEqual(usage, {"prompt": 2000, "response": 40, "cached": 1792})

    def test_missing_usage_is_zeroed_not_crashed(self):
        for extractor, payload in (
            (OpenAIHandler._usage_from_response, SimpleNamespace(usage=None)),
            (GeminiHandler._usage_from_response, SimpleNamespace(usage_metadata=None)),
        ):
            self.assertEqual(
                extractor(payload), {"prompt": 0, "response": 0, "cached": 0}
            )


def sse(*events):
    return "".join(f"event: {e.get('type')}\ndata: {json.dumps(e)}\n\n" for e in events)


class ProviderStreamTests(SimpleTestCase):
    """Whole turns through the installed SDKs; only the network is faked."""

    IMAGE = {"id": "1", "kind": "image", "name": "a.png", "mime": "image/png", "data": b"img"}
    CLAUDE_START = [
        {"type": "message_start", "message": {
            "id": "m", "type": "message", "role": "assistant", "model": "claude", "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
        }},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Half an"}},
    ]
    OPENAI_DELTA = {"type": "response.output_text.delta", "delta": "Half an"}

    def ask(self, handler, body, status=200, history=(), attachments=None):
        """(what was streamed, the stored answer) for one question."""
        def respond(request):
            self.request = json.loads(request.content)
            return httpx.Response(status, content=body, headers={"content-type": "text/event-stream"})

        async def turn():
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
                if isinstance(handler, GeminiHandler):
                    handler.client._api_client._async_httpx_client = http
                elif isinstance(handler, ClaudeHandler):
                    handler.client = AsyncAnthropic(api_key="k", max_retries=0, http_client=http)
                else:
                    handler.api_client = AsyncOpenAI(api_key="k", max_retries=0, http_client=http)
                return "".join([part async for part in handler.stream_message("SECRET", attachments)])

        handler.username, handler.session_data = "kuda", PAYLOAD
        handler.set_conversation_history(list(history))
        streamed = async_to_sync(turn)()
        return streamed, handler.get_conversation_history()[-1]

    def test_gemini_is_sent_files_with_the_question_and_in_history(self):
        reply = {"candidates": [{"content": {"role": "model", "parts": [{"text": "A cat."}]}}]}
        _, answer = self.ask(
            GeminiHandler(api_key="k"),
            f"data: {json.dumps(reply)}\n\n",
            history=[
                {"role": "system", "content": "system"},
                {"role": "user", "content": "Before", "attachments": [self.IMAGE]},
                {"role": "assistant", "content": "Done"},
            ],
            attachments=[self.IMAGE],
        )
        self.assertEqual(answer["content"], "A cat.")
        for turn, text in ((self.request["contents"][0], "Before"), (self.request["contents"][-1], "SECRET")):
            self.assertEqual(turn["parts"][0]["inlineData"]["data"], "aW1n")
            self.assertTrue(turn["parts"][1]["text"].endswith(text))

    def test_gemini_rate_limit_is_named(self):
        error = {"error": {"code": 429, "message": "Slow down", "status": "RESOURCE_EXHAUSTED"}}
        with self.assertLogs("llm_insights", "WARNING"):
            _, answer = self.ask(GeminiHandler(api_key="k"), json.dumps(error), status=429)
        self.assertIn("quota exhausted", answer["content"])
        self.assertTrue(answer["error"])

    def test_claude_refusal_names_its_category(self):
        _, answer = self.ask(ClaudeHandler(api_key="k"), sse(
            *self.CLAUDE_START,
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "usage": {"output_tokens": 3}, "delta": {
                "stop_reason": "refusal", "stop_sequence": None,
                "stop_details": {"type": "refusal", "category": "cyber", "explanation": None},
            }},
            {"type": "message_stop"},
        ))
        self.assertTrue(answer["refusal"])
        self.assertIn("(category: cyber)", answer["content"])

    def test_an_answer_that_fails_midway_keeps_its_text_and_is_an_error(self):
        failed = {"type": "response.failed", "response": {
            "output": [], "usage": None, "error": {"code": "server_error", "message": "Overloaded"},
        }}
        for handler, body in (
            (ClaudeHandler(api_key="k"), sse(*self.CLAUDE_START, {"type": "error", "error": {"message": "Overloaded"}})),
            (OpenAIHandler(api_key="k"), sse(self.OPENAI_DELTA, {"type": "error", "message": "Overloaded"})),
            (OpenAIHandler(api_key="k"), sse(self.OPENAI_DELTA, failed)),
        ):
            with self.subTest(body=body), self.assertLogs("llm_insights") as logs:
                streamed, answer = self.ask(handler, body)
                self.assertEqual(answer["content"], streamed)
                self.assertRegex(streamed, r"(?s)^Half an\n\n.*Overloaded")
                self.assertTrue(answer["error"])
                self.assertEqual([r.levelname for r in logs.records], ["WARNING"])

    def test_autumns_own_crash_is_logged_as_an_error_without_its_text(self):
        handler = ClaudeHandler(api_key="k")
        with patch.object(handler, "_system_param", side_effect=ValueError("SECRET")):
            with self.assertLogs("llm_insights", "ERROR") as logs:
                _, answer = self.ask(handler, "")
        self.assertTrue(answer["error"])
        self.assertEqual(
            [m["role"] for m in handler.get_conversation_history()], ["system", "user", "assistant"]
        )
        self.assertIn("_stream_answer", logs.output[0])
        self.assertNotIn("SECRET", logs.output[0])


class ClaudeRefusalContextTests(SimpleTestCase):
    def test_refused_pair_is_not_replayed_to_the_provider(self):
        handler = ClaudeHandler(model="claude-opus-5", api_key="k")
        handler.username = "kuda"
        handler.session_data = PAYLOAD
        handler.set_conversation_history(
            [
                {"role": "system", "content": PAYLOAD},
                {"role": "user", "content": "benign question"},
                {"role": "assistant", "content": "benign answer"},
                {"role": "user", "content": "question that tripped a classifier"},
                {"role": "assistant", "content": "declined", "refusal": True},
            ]
        )

        messages = handler._messages("rephrased question")

        self.assertEqual(
            [m["content"] for m in messages],
            ["benign question", "benign answer", "rephrased question"],
        )


class FakeStreamingHandler(BaseLLMHandler):
    """Fakes only the provider's part; the turn itself runs on the real base."""

    def __init__(self):
        super().__init__("fake-model")

    def _messages(self, message, attachments=None):
        return []

    async def _stream_answer(self, messages, system_text):
        yield "Hello"
        yield " world"
        yield {"content": "Hello world", "usage": {"prompt": 1, "response": 2}}


class ChatListTests(SimpleTestCase):
    def test_fallback_chat_title_uses_prompt_until_llm_title_is_available(self):
        self.assertEqual(fallback_chat_title("  What did I work on?  "), "What did I work on?")
        self.assertEqual(
            fallback_chat_title("x" * 45),
            f"{'x' * 40}...",
        )

    def test_chats_are_grouped_by_recency(self):
        now = timezone.now()
        today, yesterday, this_week, old = (
            SimpleNamespace(updated_at=now - timedelta(days=days)) for days in (0, 1, 3, 400)
        )
        self.assertEqual(
            group_chats_by_recency([today, yesterday, this_week, old]),
            [
                ("Today", [today]),
                ("Yesterday", [yesterday]),
                ("Previous 7 days", [this_week]),
                ("Older", [old]),
            ],
        )


# TransactionTestCase (not TestCase): this code path calls close_old_connections(),
# which closes the connection mid-test when TestCase wraps the test in a transaction.
# SQLite hides this (in-memory test connections can't be closed); Postgres doesn't.
class PerformLlmAnalysisStreamTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="stream-user")
        self.chat = LLMChat.objects.create(
            user=self.user, title="Stream test", model="fake:fake-model"
        )
        self.handler = FakeStreamingHandler()

    def ask(self, prompt):
        async def collect_chunks():
            return [
                chunk
                async for chunk in perform_llm_analysis_stream(
                    llm_handler=self.handler,
                    sessions=[],
                    user_prompt=prompt,
                    username=self.user.username,
                    chat_id=self.chat.id,
                )
            ]

        return async_to_sync(collect_chunks)()

    def test_streaming_analysis_yields_chunks_and_persists_final_history(self):
        self.assertEqual(self.ask("Say hello"), ["Hello", " world"])
        self.assertIsNotNone(self.handler.session_data)
        self.assertEqual(self.chat.messages.count(), 3)
        assistant = self.chat.messages.get(role="assistant")
        self.assertEqual(assistant.content, "Hello world")
        self.assertEqual(assistant.metadata["model"], "fake-model")
        self.assertEqual(assistant.metadata["usage"], {"prompt": 1, "response": 2})

    def test_partial_stream_failure_persists_recoverable_messages(self):
        async_to_sync(save_partial_stream_messages)(
            self.chat.id,
            previous_history=[],
            llm_handler=self.handler,
            user_prompt="Start streaming",
            assistant_content="Partial answer\n\nStream error: connection closed",
            model="fake-model",
            error_message="connection closed",
        )

        messages = list(self.chat.messages.all())
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0].role, "user")
        self.assertEqual(messages[0].content, "Start streaming")
        self.assertEqual(messages[1].role, "assistant")
        self.assertIn("Partial answer", messages[1].content)
        self.assertTrue(messages[1].metadata["error"])
        self.assertEqual(messages[1].metadata["error_message"], "connection closed")

    def test_resumed_turn_persists_only_the_new_entries(self):
        self.handler.set_conversation_history(
            [
                {"role": "system", "content": "old snapshot"},
                {"role": "user", "content": "q1"},
                {"role": "assistant", "content": "a1"},
            ]
        )

        self.ask("q2")

        self.assertEqual(
            [(m.role, m.content) for m in self.chat.messages.all()],
            [("user", "q2"), ("assistant", "Hello world")],
        )

    def test_partial_recovery_sees_entries_the_handler_appended(self):
        # Regression: the handler used to alias the view's history list, so the
        # recovery boundary moved with the handler, the delta computed to empty,
        # and the turn's real entries were replaced by a synthetic pair.
        view_history = [
            {"role": "system", "content": "snapshot"},
            {"role": "user", "content": "q1"},
            {"role": "assistant", "content": "a1"},
        ]
        self.handler.set_conversation_history(view_history)
        self.handler.conversation_history.append({"role": "user", "content": "q2"})
        self.handler.conversation_history.append(
            {"role": "assistant", "content": "real answer", "usage": {"prompt": 5}}
        )

        self.assertEqual(len(view_history), 3, "handler must not mutate the caller's list")

        async_to_sync(save_partial_stream_messages)(
            self.chat.id,
            previous_history=view_history,
            llm_handler=self.handler,
            user_prompt="q2",
            assistant_content="ignored",
            model="fake-model",
            error_message="db blew up",
        )

        persisted = list(self.chat.messages.all())
        self.assertEqual([m.role for m in persisted], ["user", "assistant"])
        self.assertEqual(persisted[1].content, "real answer")
