"""Tool-calling chat models for the research desk's analyst agents.

llm/provider.py (plain text in, text out via raw httpx) is what synthesize_answer uses and
remains unchanged for the existing /ask graph. The desk's analysts need real tool-calling
loops and structured output, which a plain completions call can't do, so this module goes
through langchain-openai's ChatOpenAI pointed at each provider's OpenAI-compatible endpoint
instead — OpenRouter, Groq and a local Ollama server all expose that same API shape, so one
class covers all three.

Order matters, and must stay in this order (RunnableWithFallbacks does not expose
bind_tools/with_structured_output itself): bind tools or an output schema to EACH model
first, then apply with_fallbacks — never the other way around.

Root-caused live: the research desk's ~10-13 LLM calls per question exhausted Groq's
free-tier daily request cap (100/day) and per-minute token cap under normal use, and the
configured OpenRouter fallback model sits on its own shared, rate-limited free pool — so in
practice, when the Groq primary failed, the fallback was often not actually available either.
Cloud (settings.primary_*, then settings.fallback_*) stays this chain's first choice: it
answers in low single-digit seconds when it works, versus several minutes for local CPU-bound
inference, so trying local first would make the common case slower for no benefit. A local
Ollama model (settings.desk_local_fallback_*) is the LAST entry in the fallback list instead —
reached only once both cloud attempts have already failed (429/rate-limit, a validation
error, anything with_fallbacks() treats as a request failure) — trading speed for an
unlimited, no-cost path that still finishes the request rather than failing it outright.
with_fallbacks() only fails over on a request error; a fallback response that just ignores
the tool/schema binding without erroring would slip through this layer uncaught.

Two fixes, both root-caused live:
- Stock RunnableWithFallbacks re-raises only the FIRST model's error once every model has
  failed, so a desk run where Ollama was unreachable still showed Groq's 429 as its only
  error. _FallbacksReportingAllErrors raises one ChatModelError naming every model's own error.
- qwen3.5 runs in thinking mode by default and spent 1000+ tokens (~70-90s at ~15 tok/s on
  this machine) reasoning before each answer. The local fallback is sent reasoning_effort
  "none", which Ollama's OpenAI-compatible endpoint maps to thinking off; cloud models are
  left on their own defaults."""
import logging
import time

from langchain_core.runnables.config import ensure_config
from langchain_core.runnables.fallbacks import RunnableWithFallbacks
from langchain_openai import ChatOpenAI

from acutrader_agent.config import settings

_ERROR_CHARS_PER_MODEL = 300
logger = logging.getLogger("acutrader_agent.desk_llm")

_BASE_URLS = {
    "OPENROUTER": "https://openrouter.ai/api/v1",
    "GROQ": "https://api.groq.com/openai/v1",
    "GEMINI": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "OLLAMA": settings.ollama_base_url,
}


class ChatModelError(Exception):
    pass


class _FallbacksReportingAllErrors(RunnableWithFallbacks):
    """RunnableWithFallbacks that, when every model fails, says why each one failed."""

    labels: list[str] = []

    def invoke(self, input, config=None, **kwargs):
        errors = []
        # LangGraph puts the running node's name in the config it propagates to nested runnables,
        # so each attempt below can be logged against the desk node that made it.
        node = ensure_config(config).get("metadata", {}).get("langgraph_node", "?")
        for label, runnable in zip(self.labels, self.runnables):
            started = time.monotonic()
            try:
                result = runnable.invoke(input, config, **kwargs)
            except self.exceptions_to_handle as e:
                logger.info("desk llm node=%s model=%s FAILED in %.1fs: %s: %s", node, label,
                            time.monotonic() - started, type(e).__name__, str(e)[:160])
                errors.append(f"{label}: {type(e).__name__}: {str(e)[:_ERROR_CHARS_PER_MODEL]}")
                continue
            logger.info("desk llm node=%s model=%s OK in %.1fs", node, label, time.monotonic() - started)
            return result
        raise ChatModelError("all models failed — " + " | ".join(errors))


def _api_key_for(provider_name: str) -> str:
    if provider_name == "OLLAMA":
        return "ollama"  # Ollama's OpenAI-compatible endpoint ignores this but requires a value
    if provider_name == "OPENROUTER":
        return settings.openrouter_api_key
    if provider_name == "GEMINI":
        return settings.gemini_api_key
    return settings.groq_api_key


def _chat_model_for(provider_name: str, model: str, temperature: float) -> ChatOpenAI:
    base_url = _BASE_URLS.get(provider_name)
    if base_url is None:
        raise ChatModelError(f"unknown provider '{provider_name}'")
    api_key = _api_key_for(provider_name)
    if not api_key or not model:
        raise ChatModelError(f"missing api key or model for provider '{provider_name}'")
    extra = {"reasoning_effort": "none"} if provider_name == "OLLAMA" else {}
    return ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        max_tokens=settings.desk_llm_max_output_tokens,
        timeout=settings.desk_llm_timeout_seconds,
        **extra,
    )


def _labels() -> list[str]:
    return [
        f"{settings.primary_provider}/{settings.primary_model}",
        f"{settings.fallback_provider}/{settings.fallback_model}",
        f"{settings.desk_local_fallback_provider}/{settings.desk_local_fallback_model}",
    ]


def _primary_and_fallbacks(temperature: float) -> tuple[ChatOpenAI, list[ChatOpenAI]]:
    """Desk-specific chain: cloud primary first, then cloud fallback, then local Ollama last
    (see this module's docstring) — local is only ever reached once both cloud attempts have
    already failed, keeping the common (cloud succeeds) case as fast as possible."""
    primary = _chat_model_for(settings.primary_provider, settings.primary_model, temperature)
    fallbacks = [
        _chat_model_for(settings.fallback_provider, settings.fallback_model, temperature),
        _chat_model_for(settings.desk_local_fallback_provider, settings.desk_local_fallback_model, temperature),
    ]
    return primary, fallbacks


def with_tools(tools: list, temperature: float = 0.2):
    """A tool-calling runnable: primary model (bound to `tools`) with automatic fallback,
    in order, to each fallback model (also bound to the same tools) on any request failure."""
    primary, fallbacks = _primary_and_fallbacks(temperature)
    return _FallbacksReportingAllErrors(
        runnable=primary.bind_tools(tools),
        fallbacks=[m.bind_tools(tools) for m in fallbacks],
        labels=_labels(),
    )


def with_structured_output(schema, temperature: float = 0.1):
    """A runnable that returns an instance of `schema` (a Pydantic model) directly, with the
    same primary/fallback routing as with_tools. Use for the judge-free nodes that just need
    one shaped response (e.g. researcher's DeskAnswer, skeptic's Review) with no tool loop."""
    primary, fallbacks = _primary_and_fallbacks(temperature)
    return _FallbacksReportingAllErrors(
        runnable=primary.with_structured_output(schema),
        fallbacks=[m.with_structured_output(schema) for m in fallbacks],
        labels=_labels(),
    )
