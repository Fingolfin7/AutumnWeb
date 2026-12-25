from typing import AsyncIterator

import httpx
from anthropic import AnthropicError, AsyncAnthropic

from .attachments import claude_content
from .base_handler import NO_USAGE, BaseLLMHandler


class ClaudeHandler(BaseLLMHandler):
    PROVIDER_ERRORS = (AnthropicError, httpx.HTTPError)
    # max_tokens is required by the Messages API — there is no way to leave it
    # unset — so each model gets its documented output ceiling instead of an
    # arbitrary cap.
    MAX_OUTPUT_TOKENS = {
        "claude-fable-5-2": 128000,
        "claude-opus-5-5": 128000,
        "claude-sonnet-5-5": 128000,
        "claude-haiku-5-5": 128000,
    }
    DEFAULT_MAX_OUTPUT_TOKENS = 64000

    def __init__(self, model="claude-sonnet-5-5", api_key: str | None = None):
        super().__init__(model)
        if not api_key:
            raise RuntimeError("Claude API key is not configured.")
        self.client = AsyncAnthropic(api_key=api_key)

    def _max_tokens(self) -> int:
        return self.MAX_OUTPUT_TOKENS.get(self.model, self.DEFAULT_MAX_OUTPUT_TOKENS)

    @staticmethod
    def _refusal_text(stop_details) -> str:
        """Claude can decline via safety classifiers: HTTP 200, stop_reason
        "refusal", and an empty or partial content list."""
        category = (stop_details or {}).get("category")
        suffix = f" (category: {category})" if category else ""
        return (
            "Claude declined this request via its safety classifiers"
            f"{suffix}. Try rephrasing, or switch models in the selector."
        )

    def _system_param(self, system_text: str):
        """The instructions and the session payload are the largest, most stable
        part of every request, so they carry a cache breakpoint. Anything that
        varies per turn must stay out of this block or the prefix never matches."""
        return [
            {
                "type": "text",
                "text": system_text,
                "cache_control": {"type": "ephemeral"},
            }
        ]

    def _messages(self, message, attachments=None) -> list:
        """Refused turns are left out along with the prompt that triggered
        them: replaying content a safety classifier already declined tends to
        trip the same classifier again on the following turn. The pair stays in
        the database so the UI still shows what happened.
        """
        messages = []
        for m in self.conversation_history:
            if m["role"] == "user":
                messages.append(
                    {"role": "user", "content": claude_content(m["content"], m.get("attachments"))}
                )
            elif m["role"] == "assistant" and not m.get("refusal"):
                messages.append({"role": "assistant", "content": m["content"]})
            elif m["role"] == "assistant" and messages and messages[-1]["role"] == "user":
                messages.pop()
        messages.append({"role": "user", "content": claude_content(message, attachments)})
        return messages

    @staticmethod
    def _usage_from_response(response) -> dict[str, int]:
        """Anthropic reports input_tokens as the *uncached remainder*, so the
        full prompt is that plus whatever was written to and read from cache.
        Reporting input_tokens alone understates the prompt once caching works.
        """
        usage = response.usage
        cache_read = usage.cache_read_input_tokens or 0
        cache_write = usage.cache_creation_input_tokens or 0
        return {
            "prompt": usage.input_tokens + cache_read + cache_write,
            "response": usage.output_tokens,
            "cached": cache_read,
        }

    async def _stream_answer(self, messages, system_text) -> AsyncIterator[str | dict]:
        text = ""
        stop_details = None
        async with self.client.messages.stream(
            model=self.model,
            system=self._system_param(system_text),
            messages=messages,
            max_tokens=self._max_tokens(),
        ) as stream:
            async for event in stream:
                if event.type == "text":
                    text += event.text
                    yield event.text
                elif event.type == "message_delta":
                    # anthropic 0.74 leaves these out of the final message.
                    stop_details = getattr(event.delta, "stop_details", None)
            response = await stream.get_final_message()

        refused = response.stop_reason == "refusal"
        if refused:
            text = f"{text}\n\n{self._refusal_text(stop_details)}".strip()
        yield {
            "content": text or "(No content)",
            "usage": self._usage_from_response(response),
            "refusal": refused,
        }

    def _failed_answer(self, exc) -> dict:
        return {"content": f"Claude error: {exc}", "usage": NO_USAGE}

    async def generate_chat_title(self, prompt: str) -> str:
        response = await self.client.messages.create(
            model=self.model,
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Write a concise title for this Autumn insights chat. "
                        "Return only the title, with no quotes, markdown, or trailing punctuation.\n\n"
                        f"{prompt}"
                    ),
                }
            ],
            max_tokens=40,
        )
        # Thinking blocks have no text.
        return "".join(getattr(block, "text", "") for block in response.content)

    async def aclose(self):
        await self.client.close()
