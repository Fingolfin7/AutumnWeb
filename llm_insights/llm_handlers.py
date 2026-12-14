"""Keep unused provider SDKs out of web workers until a chat needs one."""

# Factory function to get the appropriate handler
def get_llm_handler(
    model="", api_keys: dict | None = None, reasoning_effort: str | None = None
):
    api_keys = api_keys or {}
    model_name_lower = model.lower()
    if "gemini" in model_name_lower:
        from .gemini_handler import GeminiHandler

        return GeminiHandler(model=model, api_key=api_keys.get("gemini"))
    if any(
        x in model_name_lower for x in ["gpt", "openai", "codex"]
    ) or model_name_lower.startswith("o"):
        from .openai_handler import OpenAIHandler

        return OpenAIHandler(
            model=model,
            api_key=api_keys.get("openai"),
            codex_token=api_keys.get("openai_chatgpt"),
            reasoning_effort=reasoning_effort,
        )
    if any(x in model_name_lower for x in ["claude", "sonnet", "haiku", "opus"]):
        from .claude_handler import ClaudeHandler

        return ClaudeHandler(model=model, api_key=api_keys.get("claude"))
    raise ValueError(f"Unsupported model provider: {model}")
