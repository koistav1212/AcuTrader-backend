"""Regression: config must not hardcode OpenRouter=primary/Groq=fallback. This repo's own
.env sets LLM_PRIMARY_PROVIDER=groq / LLM_FALLBACK_PROVIDER=openrouter — the opposite."""
from unittest.mock import patch

from acutrader_agent.llm import provider


def test_generate_calls_the_configured_primary_provider_first():
    calls = []

    def fake_call(url, api_key, model, system_prompt, user_prompt):
        calls.append((url, model))
        return "ok"

    with patch.object(provider.settings, "primary_provider", "GROQ"), \
         patch.object(provider.settings, "primary_model", "openai/gpt-oss-20b"), \
         patch.object(provider.settings, "fallback_provider", "OPENROUTER"), \
         patch.object(provider.settings, "fallback_model", "google/gemma-4-31b-it:free"), \
         patch.object(provider.settings, "groq_api_key", "gk"), \
         patch.object(provider.settings, "openrouter_api_key", "ok"), \
         patch("acutrader_agent.llm.provider._call", side_effect=fake_call):
        text, used = provider.generate("sys", "user")

    assert used == "GROQ"
    assert calls[0][0] == provider._PROVIDER_URLS["GROQ"]
    assert calls[0][1] == "openai/gpt-oss-20b"
