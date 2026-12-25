from typing import AsyncIterator

import httpx
from google import genai
from google.genai.errors import APIError
from google.genai.types import GenerateContentConfig, GoogleSearch, Part, Tool

from .attachments import gemini_parts
from .base_handler import NO_USAGE, BaseLLMHandler


class GeminiHandler(BaseLLMHandler):
    PROVIDER_ERRORS = (APIError, httpx.HTTPError)
    SEARCH_NOTE = "\n        You have access to google search to find more information if needed."

    def __init__(self, model="gemini-3.5-flash-lite", api_key: str | None = None):
        super().__init__(model)
        if not api_key:
            raise RuntimeError("Gemini API key is not configured.")
        self.client = genai.Client(api_key=api_key)

    def _messages(self, message, attachments=None) -> list:
        messages = []
        for m in self.conversation_history:
            if m["role"] == "user":
                parts = gemini_parts(m["content"], m.get("attachments"))
                messages.append({"role": "user", "parts": parts})
            elif m["role"] == "assistant":
                messages.append({"role": "model", "parts": [{"text": m["content"]}]})
        messages.append({"role": "user", "parts": gemini_parts(message, attachments)})
        return messages

    @staticmethod
    def _usage_from_response(response) -> dict[str, int]:
        """Unlike Anthropic, Google's prompt_token_count already includes the
        implicitly-cached prefix, so `cached` here is a subset of `prompt`."""
        usage = getattr(response, "usage_metadata", None)
        if not usage:
            return NO_USAGE
        return {
            "prompt": usage.prompt_token_count or 0,
            "response": (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
            "cached": usage.cached_content_token_count or 0,
        }

    def _failed_answer(self, exc) -> dict:
        if getattr(exc, "code", None) == 429:
            problem = f"Rate limit or quota exhausted for model: {self.model}."
        else:
            problem = "An error occurred communicating with Gemini."
        return {
            "content": (
                f"{problem}\n"
                f"Details: {exc}\n"
                "You can monitor usage at https://ai.dev/usage?tab=rate-limit and adjust plan if needed."
            ),
        }

    @staticmethod
    def _extract_sources(response):
        """The web pages the answer is grounded on. Any level can be missing."""
        candidates = getattr(response, "candidates", None)
        grounding = candidates[0].grounding_metadata if candidates else None
        chunks = (grounding.grounding_chunks if grounding else None) or []
        return [
            {"link": chunk.web.uri, "title": (chunk.web.title or "").strip()}
            for chunk in chunks
            if chunk.web and chunk.web.uri
        ]

    async def _stream_answer(self, messages, system_text) -> AsyncIterator[str | dict]:
        chat = self.client.aio.chats.create(
            model=self.model,
            history=messages[:-1],
            config=GenerateContentConfig(
                system_instruction=system_text,
                tools=[Tool(google_search=GoogleSearch())],
                response_modalities=["TEXT"],
            ),
        )
        # Unlike the history, a new message is refused as plain dicts.
        parts = [Part(**part) for part in messages[-1]["parts"]]
        text = ""
        response = None
        async for response in await chat.send_message_stream(parts):
            if response.text:
                text += response.text
                yield response.text
        yield {
            "content": text,
            "sources": self._extract_sources(response),
            "usage": self._usage_from_response(response),
        }

    async def generate_chat_title(self, prompt: str) -> str:
        response = await self.client.aio.models.generate_content(
            model=self.model,
            contents=prompt,
            config=GenerateContentConfig(response_modalities=["TEXT"]),
        )
        return response.text or ""

    async def aclose(self):
        # google-genai 1.11 has no public close for its async HTTP client.
        client = getattr(self.client._api_client, "_async_httpx_client", None)
        if client is not None:
            await client.aclose()
