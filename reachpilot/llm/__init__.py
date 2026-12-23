from reachpilot.llm.base import LLMError, LLMProvider, Usage
from reachpilot.settings import Settings


def make_llm(settings: Settings) -> LLMProvider:
    if settings.llm == "fake":
        from reachpilot.llm.fake import FakeLLM

        return FakeLLM()
    if settings.llm == "anthropic":
        from reachpilot.llm.anthropic import AnthropicLLM

        return AnthropicLLM(settings.anthropic_api_key, settings.anthropic_model)
    if settings.llm == "openai":
        from reachpilot.llm.openai import OpenAILLM

        return OpenAILLM(settings.openai_api_key, settings.openai_model)
    if settings.llm == "ollama":
        from reachpilot.llm.ollama import OllamaLLM

        return OllamaLLM(settings.ollama_url, settings.ollama_model)
    raise ValueError(f"Unknown LLM provider: {settings.llm!r} (use fake, anthropic, openai or ollama)")


__all__ = ["LLMError", "LLMProvider", "Usage", "make_llm"]
