import os
from pathlib import Path

from dotenv import load_dotenv

# The agent is a separate process from the Node backend, so it never inherits the backend's
# environment just because both run from the same repo checkout — each process only sees what
# was exported into its own shell before it started. Load backend/.env explicitly so the shared
# LLM_* / OPENROUTER_* / GROQ_* vars (see the Settings docstring) actually reach this process.
# load_dotenv() never overrides a var already set in the real environment (e.g. in production).
_REPO_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_REPO_ROOT / "backend" / ".env")


class Settings:
    """Env-driven settings. Reuses the same env var names as backend/src/modules/llm/llm.provider.js
    so a single .env works for both services."""

    def __init__(self):
        self.backend_url = os.getenv("BACKEND_URL", "http://localhost:4000")

        # Provider-agnostic, matching the real routing in backend/src/modules/llm/llm.provider.js:
        # LLM_PRIMARY_PROVIDER/LLM_FALLBACK_PROVIDER pick WHICH client (openrouter vs groq) fills
        # each role; LLM_PRIMARY_MODEL/LLM_FALLBACK_MODEL are the model for that role, independent
        # of which provider it ends up calling. Do not assume OpenRouter=primary, Groq=fallback —
        # this repo's own .env configures the opposite (groq primary, openrouter fallback).
        self.primary_provider = os.getenv("LLM_PRIMARY_PROVIDER", "OPENROUTER").upper()
        self.fallback_provider = os.getenv("LLM_FALLBACK_PROVIDER", "GROQ").upper()
        self.primary_model = os.getenv("LLM_PRIMARY_MODEL") or os.getenv("OPENROUTER_MODEL", "")
        self.fallback_model = os.getenv("LLM_FALLBACK_MODEL") or os.getenv("GROQ_MODEL", "")
        self.openrouter_api_key = os.getenv("OPENROUTER_API_KEY", "")
        self.groq_api_key = os.getenv("GROQ_API_KEY", "")
        # Google AI Studio key (aistudio.google.com → Get API key). Used when any desk chain slot
        # is set to provider GEMINI, via Gemini's OpenAI-compatible endpoint (llm/chat_model.py).
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "")
        self.llm_max_output_tokens = int(os.getenv("ASK_LLM_MAX_OUTPUT_TOKENS", "1200"))
        self.llm_timeout_seconds = float(os.getenv("ASK_LLM_TIMEOUT_SECONDS", "30"))

        # Separate, much longer per-call timeout for the desk graph's own chat models
        # (llm/chat_model.py). Root-caused live: with the desk primary model now local Ollama
        # on an 8GB machine under real load, a single researcher call (combining 3 analyst
        # reports into one structured DeskAnswer) reliably exceeded the original 30s shared
        # timeout mid-generation — httpx aborted the request client-side and it surfaced as
        # "Request timed out", even though the model was still actively computing (confirmed
        # via Activity Monitor-equivalent process CPU-time sampling: still climbing at abort
        # time). Kept separate from llm_timeout_seconds so this fix can't change the original
        # /ask graph's (cloud-only, already-fast) timeout behavior.
        self.desk_llm_timeout_seconds = float(os.getenv("ASK_DESK_LLM_TIMEOUT_SECONDS", "180"))

        # Thresholds (the "agentic" decision points, named constants so they're auditable)
        self.default_window_days = int(os.getenv("ASK_DEFAULT_WINDOW_DAYS", "7"))
        self.widened_window_days = int(os.getenv("ASK_WIDENED_WINDOW_DAYS", "30"))
        self.min_articles_before_widen = int(os.getenv("ASK_MIN_ARTICLES_BEFORE_WIDEN", "3"))
        self.min_impact_score = float(os.getenv("ASK_MIN_IMPACT_SCORE", "0.3"))
        # rank_and_filter's ranking weight: impact_score alone picked the same high-impact-but-
        # generic articles for every question regardless of what was asked (verified: Broadcom
        # financing / state AG lawsuit / infra-financing questions all came back "no evidence"
        # even though those articles exist in the fetched corpus — they just never outranked the
        # day's single dominant high-impact story cluster). Weighted toward relevance so articles
        # that actually address the question can out-rank generic high-impact ones; impact_score
        # still gates materiality via min_impact_score below, so low-substance-but-relevant-sounding
        # articles still can't get in on relevance alone.
        self.question_relevance_weight = float(os.getenv("ASK_QUESTION_RELEVANCE_WEIGHT", "0.6"))
        self.top_k_events = int(os.getenv("ASK_TOP_K_EVENTS", "8"))
        self.fallback_top_k_events = int(os.getenv("ASK_FALLBACK_TOP_K_EVENTS", "3"))
        self.max_synth_retries = int(os.getenv("ASK_MAX_SYNTH_RETRIES", "1"))
        self.max_widen_retries = int(os.getenv("ASK_MAX_WIDEN_RETRIES", "1"))

        self.http_timeout_seconds = float(os.getenv("ASK_HTTP_TIMEOUT_SECONDS", "15"))

        # Research desk (multi-agent /ask/desk): each analyst gets its own bounded tool loop.
        self.max_analyst_tool_rounds = int(os.getenv("ASK_MAX_ANALYST_TOOL_ROUNDS", "3"))
        self.max_skeptic_retries = int(os.getenv("ASK_MAX_SKEPTIC_RETRIES", "1"))
        # The desk graph (research desk) makes far more LLM calls per question than the
        # original /ask graph, which hit Groq's free-tier daily request cap (100/day) and
        # per-minute token cap under normal use. Cloud (primary_provider/primary_model, then
        # fallback_provider/fallback_model) stays the desk graph's first choice too — when it
        # works, it answers in seconds, far faster than local inference. A local Ollama model
        # is only the LAST resort in the chain, tried after both cloud options have already
        # failed (429/rate-limit, a validation error, or any other request failure) — not used
        # proactively, so the common case (cloud succeeds) keeps the fastest possible
        # end-to-end response time. The original /ask graph (llm/provider.py) is untouched.
        self.desk_local_fallback_provider = os.getenv("ASK_DESK_LOCAL_FALLBACK_PROVIDER", "OLLAMA").upper()
        self.desk_local_fallback_model = os.getenv("ASK_DESK_LOCAL_FALLBACK_MODEL", "qwen3.5:2b")
        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")

        # Separate, higher token budget for the desk graph's own chat models (llm/chat_model.py).
        # Root-caused live: the primary model (a reasoning model, openai/gpt-oss-20b) spends part
        # of its output budget on internal reasoning before the final JSON; researcher's DeskAnswer
        # (combining three analyst reports) reliably exhausted the original shared
        # ASK_LLM_MAX_OUTPUT_TOKENS=1200 budget before finishing, which Groq reports as
        # "max completion tokens reached before generating a valid document" — surfaced up the
        # stack as the misleading-sounding json_validate_failed. Reproduced 2/3 failures at 1200,
        # 0/5 failures at 3000, with the same prompt. Kept separate from llm_max_output_tokens
        # (used by the original /ask graph's provider.py) so this fix can't change that graph's
        # behavior or cost.
        self.desk_llm_max_output_tokens = int(os.getenv("ASK_DESK_LLM_MAX_OUTPUT_TOKENS", "3000"))


settings = Settings()
