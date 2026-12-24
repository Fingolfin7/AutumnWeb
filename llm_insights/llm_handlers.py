"""Keep unused provider SDKs out of web workers until a chat needs one."""


def get_llm_handler(model, api_keys, reasoning_effort: str | None = None):
    if model.startswith("gemini"):
        from .gemini_handler import GeminiHandler

        return GeminiHandler(model=model, api_key=api_keys.get("gemini"))
    if model.startswith("gpt"):
        from .openai_handler import OpenAIHandler

        return OpenAIHandler(
            model=model,
            api_key=api_keys.get("openai"),
            codex_token=api_keys.get("openai_chatgpt"),
            reasoning_effort=reasoning_effort,
        )
    if model.startswith("claude"):
        from .claude_handler import ClaudeHandler

        return ClaudeHandler(model=model, api_key=api_keys.get("claude"))
    raise ValueError(f"Unsupported model provider: {model}")
