"""Construction-only tests — no network calls. Verifies the bind-then-fallback wiring is
valid against the installed langchain-openai/langchain-core versions, and that missing
config fails loudly rather than silently falling through to a broken client."""
import pytest
from langchain_core.runnables.fallbacks import RunnableWithFallbacks
from langchain_core.tools import tool

from acutrader_agent.config import settings
from acutrader_agent.llm import chat_model
from acutrader_agent.graph.schemas import Review


@tool
def _dummy_tool() -> str:
    """A no-op tool used only to exercise bind_tools wiring."""
    return "ok"


@pytest.fixture(autouse=True)
def _valid_settings(monkeypatch):
    monkeypatch.setattr(settings, "primary_provider", "GROQ")
    monkeypatch.setattr(settings, "primary_model", "test-primary-model")
    monkeypatch.setattr(settings, "groq_api_key", "sk-test-groq")
    monkeypatch.setattr(settings, "fallback_provider", "OPENROUTER")
    monkeypatch.setattr(settings, "fallback_model", "test-fallback-model")
    monkeypatch.setattr(settings, "openrouter_api_key", "sk-test-openrouter")
    monkeypatch.setattr(settings, "desk_local_fallback_provider", "OLLAMA")
    monkeypatch.setattr(settings, "desk_local_fallback_model", "test-local-model")


def test_with_tools_builds_a_runnable_with_fallbacks():
    runnable = chat_model.with_tools([_dummy_tool])
    assert isinstance(runnable, RunnableWithFallbacks)
    assert runnable.fallbacks  # the secondary model is actually wired in, not dropped


def test_with_structured_output_builds_a_runnable_with_fallbacks():
    runnable = chat_model.with_structured_output(Review)
    assert isinstance(runnable, RunnableWithFallbacks)
    assert runnable.fallbacks


def test_missing_api_key_raises_instead_of_silently_building_a_broken_client(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "")
    with pytest.raises(chat_model.ChatModelError):
        chat_model.with_tools([_dummy_tool])


def test_unknown_provider_raises(monkeypatch):
    monkeypatch.setattr(settings, "primary_provider", "BOGUS")
    with pytest.raises(chat_model.ChatModelError):
        chat_model.with_tools([_dummy_tool])


def test_cloud_is_primary_and_local_ollama_is_the_last_fallback():
    """Local inference is minutes slower than cloud when cloud works, so cloud must stay the
    first attempt in every case — local is only ever reached once both cloud models have
    already failed (429, a validation error, etc.), never tried proactively."""
    runnable = chat_model.with_tools([_dummy_tool])
    assert runnable.bound.model_name == "test-primary-model"
    fallback_models = [fb.bound.model_name for fb in runnable.fallbacks]
    assert fallback_models == ["test-fallback-model", "test-local-model"]


def test_only_the_local_ollama_fallback_has_thinking_turned_off():
    """qwen3.5 spent 1000+ tokens (~70-90s) thinking before each answer; the local fallback is
    sent reasoning_effort="none". Cloud models keep their own defaults."""
    runnable = chat_model.with_tools([_dummy_tool])
    efforts = [runnable.bound.reasoning_effort] + [fb.bound.reasoning_effort for fb in runnable.fallbacks]
    assert efforts == [None, None, "none"]


def test_when_every_model_fails_the_error_names_each_model_and_its_own_error():
    """Stock with_fallbacks re-raises only the first model's error, which hid an unreachable
    Ollama behind Groq's 429. Every model's failure must show up."""
    from langchain_core.runnables import RunnableLambda

    def _fail(msg):
        def f(_):
            raise RuntimeError(msg)
        return RunnableLambda(f)

    chain = chat_model._FallbacksReportingAllErrors(
        runnable=_fail("groq 429"),
        fallbacks=[_fail("openrouter 429"), _fail("ollama connection refused")],
        labels=["GROQ/a", "OPENROUTER/b", "OLLAMA/c"],
    )
    with pytest.raises(chat_model.ChatModelError) as exc:
        chain.invoke("hi")
    msg = str(exc.value)
    for part in ("GROQ/a", "groq 429", "OPENROUTER/b", "openrouter 429", "OLLAMA/c", "ollama connection refused"):
        assert part in msg


def test_the_first_model_that_succeeds_is_returned_without_trying_the_rest():
    from langchain_core.runnables import RunnableLambda

    calls = []

    def _ok(name):
        def f(_):
            calls.append(name)
            return name
        return RunnableLambda(f)

    def _fail(_):
        calls.append("primary")
        raise RuntimeError("429")

    chain = chat_model._FallbacksReportingAllErrors(
        runnable=RunnableLambda(_fail), fallbacks=[_ok("fallback"), _ok("local")], labels=["p", "f", "l"]
    )
    assert chain.invoke("hi") == "fallback"
    assert calls == ["primary", "fallback"]
