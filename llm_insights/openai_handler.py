import logging
from typing import AsyncIterator

import httpx
from openai import AsyncOpenAI, OpenAIError

from users.codex_auth import CODEX_CHATGPT_BASE_URL

from .attachments import openai_content
from .base_handler import NO_USAGE, BaseLLMHandler

logger = logging.getLogger(__name__)


def _without_refused_params(request, exc):
    """The request without the parameters the ChatGPT endpoint named as
    unsupported. Raises exc again when it is about anything else."""
    error = str(exc).lower()
    refused = {name for name in request if f"unsupported parameter: {name}" in error}
    if not refused:
        raise exc
    if refused & {"tools", "include"}:
        refused |= {"tools", "include"}
    return {name: value for name, value in request.items() if name not in refused}


class OpenAIHandler(BaseLLMHandler):
    PROVIDER_ERRORS = (OpenAIError, httpx.HTTPError)
    CHAT_TITLE_MODEL = "gpt-6-luna"
    AUTH_API = "api"
    AUTH_CODEX = "codex"
    AUTH_CODEX_WITH_API_FALLBACK = "codex_with_api_fallback"
    SEARCH_NOTE = "\n        You have access to web search to find more information if needed."

    def __init__(
        self,
        model="gpt-6-luna",
        api_key: str | None = None,
        codex_token: str | None = None,
        reasoning_effort: str | None = "high",
    ):
        super().__init__(model)
        self.api_key = api_key
        self.reasoning_effort = reasoning_effort
        self.api_client = None
        self.codex_client = None
        self.auth_mode = self.AUTH_API
        if codex_token:
            self.codex_client = AsyncOpenAI(api_key=codex_token, base_url=CODEX_CHATGPT_BASE_URL)
            self.auth_mode = self.AUTH_CODEX_WITH_API_FALLBACK if api_key else self.AUTH_CODEX

    def _messages(self, message, attachments=None) -> list:
        messages = [
            {"role": m["role"], "content": openai_content(m["content"], m.get("attachments"))}
            for m in self.conversation_history
            if m["role"] in ("user", "assistant")
        ]
        messages.append({"role": "user", "content": openai_content(message, attachments)})
        return messages

    def _codex_input(self, messages):
        items = []
        for msg in messages:
            content = msg["content"]
            # A user turn with files is already a list of input parts.
            if not isinstance(content, list):
                part_type = "output_text" if msg["role"] == "assistant" else "input_text"
                content = [{"type": part_type, "text": content}]
            items.append({"role": msg["role"], "content": content})
        return items

    def _api_client(self):
        if self.api_client is None:
            if not self.api_key:
                raise RuntimeError("OpenAI API key is not configured.")
            self.api_client = AsyncOpenAI(api_key=self.api_key)
        return self.api_client

    async def _stream_answer(self, messages, system_text) -> AsyncIterator[str | dict]:
        request = {
            "model": self.model,
            "tools": [{"type": "web_search"}],
            "include": ["web_search_call.action.sources"],
            "reasoning": {"effort": self.reasoning_effort},
        }
        auth_source = "api_key"
        if self.codex_client:
            try:
                async for part in self._stream_codex(
                    {
                        **request,
                        "instructions": system_text,
                        "input": self._codex_input(messages),
                        "max_output_tokens": 4096,
                        "store": False,
                    }
                ):
                    yield part
                return
            except Exception as exc:
                if self.auth_mode == self.AUTH_CODEX:
                    raise
                logger.warning("Insights ChatGPT login failed, using the API key: %s", type(exc).__name__)
                auth_source = "api_key_fallback"
        request["input"] = [{"role": "system", "content": system_text}, *messages]
        async for part in self._stream_response(self._api_client(), request, auth_source):
            yield part

    async def _stream_codex(self, request) -> AsyncIterator[str | dict]:
        try:
            async for part in self._stream_response(self.codex_client, request, "codex"):
                yield part
        except Exception as exc:
            request = _without_refused_params(request, exc)
            async for part in self._stream_response(self.codex_client, request, "codex"):
                yield part

    async def _stream_response(self, client, request, auth_source) -> AsyncIterator[str | dict]:
        chunks = []
        answer = {"sources": [], "usage": NO_USAGE, "auth_source": auth_source}
        async for event in await client.responses.create(**request, stream=True):
            if event.type == "response.output_text.delta":
                chunks.append(event.delta)
                yield event.delta
            elif event.type == "error":
                raise OpenAIError(event.message)
            elif event.type in {"response.completed", "response.incomplete", "response.failed"}:
                answer["sources"] = self._extract_sources(event.response)
                answer["usage"] = self._usage_from_response(event.response)
                if event.type == "response.failed":
                    answer["error"] = True
                    logger.warning(
                        "Insights provider error: response.failed model=%s code=%s",
                        self.model,
                        getattr(event.response.error, "code", None),
                    )
                    message = getattr(event.response.error, "message", None) or "OpenAI response failed."
                    chunks.append(f"\n\nOpenAI error: {message}")
                    yield chunks[-1]
        yield {"content": "".join(chunks).strip(), **answer}

    def _failed_answer(self, exc) -> dict:
        return {"content": f"OpenAI error: {exc}", "usage": NO_USAGE, "auth_source": self.auth_mode}

    async def generate_chat_title(self, prompt: str) -> str:
        if self.codex_client:
            try:
                return await self._create_title(self.codex_client, prompt)
            except Exception:
                if self.auth_mode == self.AUTH_CODEX:
                    raise
        return await self._create_title(self._api_client(), prompt)

    async def _create_title(self, client, prompt) -> str:
        request = {
            "model": self.CHAT_TITLE_MODEL,
            "instructions": (
                "You write concise conversation titles. Return only the title, "
                "with no quotes, markdown, or trailing punctuation."
            ),
            "input": self._codex_input([{"role": "user", "content": prompt}]),
            "max_output_tokens": 40,
            "store": False,
        }
        try:
            response = await client.responses.create(**request)
        except Exception as exc:
            response = await client.responses.create(**_without_refused_params(request, exc))
        return response.output_text

    @staticmethod
    def _extract_sources(response):
        """The web pages cited or searched, each once."""
        titles = {}
        for item in response.output or []:
            if item.type == "message":
                for part in item.content or []:
                    for annotation in getattr(part, "annotations", None) or []:
                        if annotation.type == "url_citation" and annotation.url:
                            titles.setdefault(annotation.url, annotation.title or annotation.url)
            elif item.type == "web_search_call":
                # Only searches list sources, and those that aren't pages have no url.
                for source in getattr(item.action, "sources", None) or []:
                    if source.url:
                        titles.setdefault(source.url, getattr(source, "title", None) or source.url)
        return [{"link": link, "title": title} for link, title in titles.items()]

    @staticmethod
    def _usage_from_response(response) -> dict[str, int]:
        """Cached tokens are a subset of the prompt total, not an addition to
        it. ChatGPT can leave parts of the final snapshot empty."""
        usage = response.usage
        if not usage:
            return NO_USAGE
        return {
            "prompt": usage.input_tokens or 0,
            "response": usage.output_tokens or 0,
            "cached": getattr(usage.input_tokens_details, "cached_tokens", 0) or 0,
        }

    async def aclose(self):
        for client in (self.api_client, self.codex_client):
            if client is not None:
                await client.close()
