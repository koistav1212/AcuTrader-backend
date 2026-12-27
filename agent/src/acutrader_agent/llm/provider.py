"""Primary/fallback LLM provider, mirroring backend/src/modules/llm/llm.provider.js's routing:
LLM_PRIMARY_PROVIDER / LLM_FALLBACK_PROVIDER each name a provider ("OPENROUTER" or "GROQ"), and
LLM_PRIMARY_MODEL / LLM_FALLBACK_MODEL are the model for that role — independent of which
provider fills it. Do not hardcode OpenRouter=primary or Groq=fallback; this repo's own .env
configures Groq as primary and OpenRouter as fallback."""
import httpx

from acutrader_agent.config import settings

_PROVIDER_URLS = {
    "OPENROUTER": "https://openrouter.ai/api/v1/chat/completions",
    "GROQ": "https://api.groq.com/openai/v1/chat/completions",
}


class LLMError(Exception):
    def __init__(self, message, provider=None):
        super().__init__(message)
        self.provider = provider


def _client_for(provider_name: str) -> tuple[str, str]:
    """Returns (url, api_key) for the named provider."""
    url = _PROVIDER_URLS.get(provider_name)
    if url is None:
        raise LLMError(f"unknown provider '{provider_name}'")
    api_key = settings.openrouter_api_key if provider_name == "OPENROUTER" else settings.groq_api_key
    return url, api_key


def _call(url: str, api_key: str, model: str, system_prompt: str, user_prompt: str) -> str:
    if not api_key or not model:
        raise LLMError(f"missing api key or model for {url}")
    resp = httpx.post(
        url,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": settings.llm_max_output_tokens,
            "temperature": 0.2,
        },
        timeout=settings.llm_timeout_seconds,
    )
    if resp.status_code != 200:
        raise LLMError(f"HTTP {resp.status_code}: {resp.text[:300]}", provider=url)
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("empty choices in LLM response", provider=url)
    content = choices[0].get("message", {}).get("content") or ""
    if not content.strip():
        raise LLMError("empty content in LLM response", provider=url)
    return content.strip()


def generate(system_prompt: str, user_prompt: str) -> tuple[str, str]:
    """Returns (text, provider_name_used). Tries primary, falls back once on any failure."""
    primary_url, primary_key = _client_for(settings.primary_provider)
    try:
        text = _call(primary_url, primary_key, settings.primary_model, system_prompt, user_prompt)
        return text, settings.primary_provider
    except LLMError as primary_err:
        fallback_url, fallback_key = _client_for(settings.fallback_provider)
        try:
            text = _call(fallback_url, fallback_key, settings.fallback_model, system_prompt, user_prompt)
            return text, settings.fallback_provider
        except LLMError as fallback_err:
            raise LLMError(
                f"both providers failed — {settings.primary_provider} ({settings.primary_model}): "
                f"{primary_err}; {settings.fallback_provider} ({settings.fallback_model}): {fallback_err}"
            ) from fallback_err
