import os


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
        self.llm_max_output_tokens = int(os.getenv("ASK_LLM_MAX_OUTPUT_TOKENS", "1200"))
        self.llm_timeout_seconds = float(os.getenv("ASK_LLM_TIMEOUT_SECONDS", "30"))

        # Thresholds (the "agentic" decision points, named constants so they're auditable)
        self.default_window_days = int(os.getenv("ASK_DEFAULT_WINDOW_DAYS", "7"))
        self.widened_window_days = int(os.getenv("ASK_WIDENED_WINDOW_DAYS", "30"))
        self.min_articles_before_widen = int(os.getenv("ASK_MIN_ARTICLES_BEFORE_WIDEN", "3"))
        self.min_impact_score = float(os.getenv("ASK_MIN_IMPACT_SCORE", "0.3"))
        self.top_k_events = int(os.getenv("ASK_TOP_K_EVENTS", "8"))
        self.fallback_top_k_events = int(os.getenv("ASK_FALLBACK_TOP_K_EVENTS", "3"))
        self.max_synth_retries = int(os.getenv("ASK_MAX_SYNTH_RETRIES", "1"))
        self.max_widen_retries = int(os.getenv("ASK_MAX_WIDEN_RETRIES", "1"))

        self.http_timeout_seconds = float(os.getenv("ASK_HTTP_TIMEOUT_SECONDS", "15"))


settings = Settings()
