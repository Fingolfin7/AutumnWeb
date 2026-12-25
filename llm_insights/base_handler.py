import logging
from typing import AsyncIterator

from .session_context import SESSION_DATA_SLOT, encode_session_data, render_session_prompt

NO_USAGE = {"prompt": 0, "response": 0, "cached": 0}

logger = logging.getLogger(__name__)


def crash_info(exc):
    """exc_info for the log without the error's text, which can quote a prompt."""
    return type(exc), None, exc.__traceback__


class BaseLLMHandler:
    """One turn of an Insights chat. Subclasses put the conversation in their
    provider's format and stream its answer."""

    SEARCH_NOTE = ""
    # What the SDK raises when the provider, not Autumn, is at fault.
    PROVIDER_ERRORS = ()
    # session_context recognises stored prompts by this text and its indentation.
    SYSTEM_PROMPT = """
        You are an expert project and time tracking analyst. Your job is to analyze projects, sessions,
        and session logs to provide insights based on the data provided.

        The user's name is {username} and this application is known as "Autumn".

        If possible please quote the session notes and dates/times for any insights you provide.
        All time and duration values are in minutes.{search_note}

        When formatting text and links please use markdown formatting.

        Sessions data:
        {session_data}
        """
    SESSION_UPDATE_NOTICE = """{username} has updated their session data.
        Refer to the new session data for the remainder of the conversation.
"""

    def __init__(self, model):
        self.model = model
        self.username = None
        self.session_data = None
        self.conversation_history = []

    def initialize_chat(self, username, sessions_data, *, force_refresh=False):
        self.username = username
        self.session_data = encode_session_data(
            sessions_data, username=username, force_refresh=force_refresh
        )

    def get_conversation_history(self) -> list:
        return self.conversation_history

    def set_conversation_history(self, history: list):
        """Adopt the stored history. Copied, never aliased: the caller's list
        marks where this turn starts, and the handler appends to its own."""
        self.conversation_history = list(history)

    def has_system_context(self) -> bool:
        return any(message["role"] == "system" for message in self.conversation_history)

    def _build_system_text(self, *, updated=False) -> str:
        template = self.SESSION_UPDATE_NOTICE + self.SYSTEM_PROMPT if updated else self.SYSTEM_PROMPT
        return template.format(
            username=self.username, search_note=self.SEARCH_NOTE, session_data=SESSION_DATA_SLOT
        )

    def _active_system_text(self) -> str:
        """The most recent stored instructions with this request's sessions."""
        for message in reversed(self.conversation_history):
            if message["role"] == "system":
                rendered = render_session_prompt(message["content"], self.session_data)
                if rendered != message["content"]:
                    return rendered
                # Keep unrecognised text in history. Build a fresh prompt
                # instead of sending a possible frozen session copy.
                break
        return render_session_prompt(self._build_system_text(), self.session_data)

    @staticmethod
    def _user_entry(message, attachments=None) -> dict:
        """A user turn for conversation history. Attachments ride along (see
        llm_insights.attachments.payload) so they are linked when saved and
        resent on later turns."""
        entry = {"role": "user", "content": message}
        if attachments:
            entry["attachments"] = list(attachments)
        return entry

    def stream_message(self, message, attachments=None) -> AsyncIterator[str]:
        """Stream the answer to message, recording the turn in the
        conversation history."""
        if not self.has_system_context():
            self.conversation_history.append(
                {"role": "system", "content": self._build_system_text()}
            )
        return self._stream_turn(message, attachments)

    def stream_update_session_data(
        self, sessions_data, user_prompt, attachments=None
    ) -> AsyncIterator[str]:
        """Swap in new session data, then stream the answer to user_prompt."""
        self.initialize_chat(self.username, sessions_data, force_refresh=True)
        self.conversation_history.append(
            {"role": "system", "content": self._build_system_text(updated=True)}
        )
        return self._stream_turn(user_prompt, attachments)

    async def _stream_turn(self, message, attachments) -> AsyncIterator[str]:
        text = ""
        try:
            async for part in self._stream_answer(
                self._messages(message, attachments), self._active_system_text()
            ):
                if isinstance(part, str):
                    text += part
                    yield part
                else:
                    answer = part
        except Exception as exc:
            if isinstance(exc, self.PROVIDER_ERRORS):
                logger.warning(
                    "Insights provider error: %s model=%s code=%s",
                    type(exc).__name__,
                    self.model,
                    getattr(exc, "status_code", None) or getattr(exc, "code", None),
                )
            else:
                logger.error(
                    "Insights answer crashed: %s", type(exc).__name__, exc_info=crash_info(exc)
                )
            answer = self._failed_answer(exc)
            failure = f"\n\n{answer['content']}" if text else answer["content"]
            yield failure
            answer.update(content=text + failure, error=True)
        self.conversation_history += [
            self._user_entry(message, attachments),
            {"role": "assistant", "model": self.model, **answer},
        ]

    def _messages(self, message, attachments=None) -> list:
        """The conversation and the new question in the provider's format,
        without system turns: only the current one is sent, separately."""
        raise NotImplementedError

    def _stream_answer(self, messages, system_text) -> AsyncIterator[str | dict]:
        """Yield the answer's text as it arrives, then a dict to store with
        the turn: content, usage and sources."""
        raise NotImplementedError

    def _failed_answer(self, exc) -> dict:
        """What to show and store when _stream_answer raises."""
        raise NotImplementedError

    async def generate_chat_title(self, prompt: str) -> str:
        raise NotImplementedError

    async def aclose(self):
        """Close the SDK's connections on the event loop that opened them.
        Left to the garbage collector, they are closed on a later request's
        loop and fail with "Event loop is closed"."""
