import { createOpenRouter } from "@openrouter/ai-sdk-provider";
import { createOpenAI } from "@ai-sdk/openai";
import { generateText } from "ai";

// Error Classifications
export const LLM_ERRORS = {
  PROVIDER_RATE_LIMIT: "PROVIDER_RATE_LIMIT",
  PROVIDER_QUOTA_EXHAUSTED: "PROVIDER_QUOTA_EXHAUSTED",
  PROVIDER_TIMEOUT: "PROVIDER_TIMEOUT",
  PROVIDER_AUTH_ERROR: "PROVIDER_AUTH_ERROR",
  PROVIDER_SERVER_ERROR: "PROVIDER_SERVER_ERROR",
  CONTEXT_TOO_LARGE: "CONTEXT_TOO_LARGE",
  EMPTY_LLM_RESPONSE: "EMPTY_LLM_RESPONSE",
  UNKNOWN_LLM_ERROR: "UNKNOWN_LLM_ERROR"
};

class LLMError extends Error {
  constructor(type, message, provider) {
    super(message);
    this.type = type;
    this.provider = provider;
  }
}

class LLMProvider {
  constructor() {
    this.primaryProvider = (process.env.LLM_PRIMARY_PROVIDER || "OPENROUTER").toUpperCase();
    this.fallbackProvider = (process.env.LLM_FALLBACK_PROVIDER || "GROQ").toUpperCase();

    this.openrouter = createOpenRouter({
      apiKey: process.env.OPENROUTER_API_KEY || "",
    });
    
    // Groq is compatible with OpenAI SDK
    // gpt-oss models reason before answering, and Groq counts those reasoning tokens against
    // max_tokens. At the default (medium) effort the NVDA forecast reasoning alone exhausted
    // even a 4000-token budget (finish_reason=length → OUTPUT_TRUNCATED on 2026-12-15 and
    // 2026-12-28). This SDK version (@ai-sdk/openai 0.0.50) has no reasoning_effort option,
    // so inject it into the request body for gpt-oss models only.
    const groqReasoningEffort = (process.env.LLM_REASONING_EFFORT || "low").toLowerCase();
    this.groq = createOpenAI({
      baseURL: "https://api.groq.com/openai/v1",
      apiKey: process.env.GROQ_API_KEY || "",
      fetch: async (url, init) => {
        if (groqReasoningEffort !== "default" && typeof init?.body === "string") {
          try {
            const body = JSON.parse(init.body);
            if (typeof body.model === "string" && body.model.includes("gpt-oss") && !body.reasoning_effort) {
              body.reasoning_effort = groqReasoningEffort;
              init = { ...init, body: JSON.stringify(body) };
            }
          } catch {
            // Not JSON: send unchanged.
          }
        }
        return fetch(url, init);
      },
    });
    
    // Gemini through its OpenAI-compatible endpoint, as the last fallback. Gemini 3.x models also
    // think before answering, so the same low reasoning effort keeps them fast and in budget.
    this.gemini = createOpenAI({
      baseURL: "https://generativelanguage.googleapis.com/v1beta/openai",
      apiKey: process.env.GEMINI_API_KEY || "",
      fetch: async (url, init) => {
        if (groqReasoningEffort !== "default" && typeof init?.body === "string") {
          try {
            const body = JSON.parse(init.body);
            if (!body.reasoning_effort) {
              body.reasoning_effort = groqReasoningEffort;
              init = { ...init, body: JSON.stringify(body) };
            }
          } catch {
            // Not JSON: send unchanged.
          }
        }
        return fetch(url, init);
      },
    });

    // The backend's LLM serves only the forecast pipeline. FORECAST_LLM_* lets it use a different
    // model from the agent, which reads LLM_PRIMARY_MODEL from the same .env: Groq's free tier
    // allows 100 requests a day per model, and research-desk questions use them up quickly.
    const rawPrimaryModels = process.env.FORECAST_LLM_PRIMARY_MODEL || process.env.LLM_PRIMARY_MODEL || process.env.OPENROUTER_MODEL || "";
    this.primaryModels = rawPrimaryModels.split(",").map(s => s.trim()).filter(Boolean);
    this.primaryModelName = this.primaryModels[0] || "";
    this.primaryModelIndex = 0;
    this.fallbackModelName = process.env.FORECAST_LLM_FALLBACK_MODEL || process.env.LLM_FALLBACK_MODEL || process.env.GROQ_MODEL || "";

    // Optional last resort. Defaults to Gemini when a GEMINI_API_KEY is present.
    this.secondFallbackProvider = (process.env.LLM_SECOND_FALLBACK_PROVIDER || (process.env.GEMINI_API_KEY ? "GEMINI" : "")).toUpperCase();
    this.secondFallbackModelName = process.env.LLM_SECOND_FALLBACK_MODEL || (this.secondFallbackProvider === "GEMINI" ? "gemini-3.5-flash" : "");

    // Providers tried in order for every request.
    this.chain = [
      { provider: this.fallbackProvider, model: this.fallbackModelName },
      ...(this.secondFallbackProvider && this.secondFallbackModelName
        ? [{ provider: this.secondFallbackProvider, model: this.secondFallbackModelName }]
        : []),
    ].filter((c) => c.model);

    // provider -> epoch ms until which it is out of quota and skipped without a request.
    this.exhaustedUntil = {};
    this.QUOTA_COOLDOWN_MS = parseInt(process.env.LLM_QUOTA_COOLDOWN_MS ?? String(30 * 60 * 1000), 10);

    // Per-model trailing 60s token usage: modelName -> Array<{ ts: number, tokens: number }>
    this.tokenBuckets = new Map();
    this.MAX_TPM = parseInt(process.env.LLM_MAX_TPM ?? "8000", 10);

    this.providerHealth = {
      [this.primaryProvider]: {
        configuredModel: this.primaryModelName || null,
        resolvedAtPreflight: false,
        lastSuccessAt: null,
        lastFailureCode: null
      },
      [this.fallbackProvider]: {
        configuredModel: this.fallbackModelName || null,
        resolvedAtPreflight: false,
        lastSuccessAt: null,
        lastFailureCode: null
      },
      ...(this.secondFallbackProvider ? {
        [this.secondFallbackProvider]: {
          configuredModel: this.secondFallbackModelName || null,
          resolvedAtPreflight: false,
          lastSuccessAt: null,
          lastFailureCode: null
        }
      } : {})
    };
    
    // Queue state
    this.isProcessingQueue = false;
    this.queue = [];
    
    // 60 seconds minimum delay
    this.DELAY_MS = 60000;
    this.MAX_RETRIES = 3;
    this.REQUEST_TIMEOUT_MS = 90000; // 90 seconds
    // Gemini's free tier is often slow under load (a trivial request took 113s on 2026-12-28).
    this.PROVIDER_TIMEOUT_MS = { GEMINI: parseInt(process.env.GEMINI_TIMEOUT_MS ?? "240000", 10) };

    this.preflightPromise = this.runPreflight().catch(err => {
      console.error(`[LLMProvider][Preflight] Fatal preflight error: ${err.message}`);
    });
  }

  _getProviderClient(providerName, modelName) {
    if (providerName === "GROQ") return this.groq(modelName);
    if (providerName === "GEMINI") return this.gemini(modelName);
    return this.openrouter(modelName);
  }

  async runPreflight() {
    const checks = [
      {
        provider: "OPENROUTER",
        url: "https://openrouter.ai/api/v1/models",
        key: process.env.OPENROUTER_API_KEY || "",
        configuredModel: this.primaryProvider === "OPENROUTER" ? this.primaryModelName : this.fallbackModelName
      },
      {
        provider: "GROQ",
        url: "https://api.groq.com/openai/v1/models",
        key: process.env.GROQ_API_KEY || "",
        configuredModel: this.primaryProvider === "GROQ" ? this.primaryModelName : this.fallbackModelName
      }
    ];

    const freeModels = {};
    for (const c of checks) {
      if (!this.providerHealth[c.provider]) {
        this.providerHealth[c.provider] = {
          configuredModel: c.configuredModel || null,
          resolvedAtPreflight: false,
          lastSuccessAt: null,
          lastFailureCode: null
        };
      }
      try {
        const res = await fetch(c.url, {
          headers: c.key ? { Authorization: `Bearer ${c.key}` } : {}
        });
        if (!res.ok) {
          console.error(`[LLMProvider][Preflight] ${c.provider} models endpoint returned HTTP ${res.status}`);
          this.providerHealth[c.provider].resolvedAtPreflight = false;
          this.providerHealth[c.provider].lastFailureCode = `PREFLIGHT_HTTP_${res.status}`;
          continue;
        }
        const json = await res.json();
        const models = Array.isArray(json?.data) ? json.data : [];
        const ids = new Set(models.map(m => m.id));

        if (c.provider === "OPENROUTER") {
          freeModels.OPENROUTER = models
            .filter(m => m.id?.endsWith(":free") || (m.pricing && String(m.pricing.prompt) === "0" && String(m.pricing.completion) === "0"))
            .map(m => m.id);
        } else {
          freeModels.GROQ = models.map(m => m.id);
        }

        if (!c.configuredModel || !ids.has(c.configuredModel)) {
          this.providerHealth[c.provider].resolvedAtPreflight = false;
          console.error(`[LLMProvider][Preflight] LOUD ERROR: Configured model "${c.configuredModel}" for ${c.provider} was NOT found in live models list!`);
        } else {
          this.providerHealth[c.provider].resolvedAtPreflight = true;
          console.log(`[LLMProvider][Preflight] ${c.provider} model "${c.configuredModel}" verified.`);
        }
      } catch (err) {
        this.providerHealth[c.provider].resolvedAtPreflight = false;
        this.providerHealth[c.provider].lastFailureCode = "PREFLIGHT_FETCH_ERROR";
        console.error(`[LLMProvider][Preflight] ${c.provider} preflight failed: ${err.message}`);
      }
    }
    return { providers: this.providerHealth, freeModels };
  }

  getHealthStatus() {
    return this.providerHealth;
  }

  _isExhausted(provider) {
    return (this.exhaustedUntil[provider] || 0) > Date.now();
  }

  _markFailure(provider, err) {
    if (this.providerHealth[provider]) this.providerHealth[provider].lastFailureCode = err.type || "UNKNOWN_LLM_ERROR";
    if (err.type === LLM_ERRORS.PROVIDER_QUOTA_EXHAUSTED) {
      const retryMs = this._parseRetryAfterMs(err.message);
      const until = Date.now() + Math.max(retryMs ?? 0, this.QUOTA_COOLDOWN_MS);
      this.exhaustedUntil[provider] = until;
      console.warn(`[LLMProvider][${provider}] Out of quota. Skipping it until ${new Date(until).toISOString()}.`);
    }
  }

  /**
   * True when every provider in the chain is currently out of quota, so further forecast requests
   * would only fail. The batch job checks this to stop early instead of failing ticker after ticker.
   */
  allProvidersExhausted() {
    return [this.primaryProvider, ...this.chain.map((c) => c.provider)].every((p) => this._isExhausted(p));
  }

  _sleep(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
  }
  
  _classifyError(error, provider) {
    const errString = (error.message || "").toLowerCase();
    const status = error.statusCode || error.status;
    
    // A daily cap (Groq "requests per day (RPD)", Gemini "...PerDay" quota) won't clear by retrying
    // in a few seconds, so it counts as exhausted rather than a rate limit.
    const dailyCap = /requests per day|\(rpd\)|per ?day|daily (limit|quota)|free-models-per-day/.test(errString);
    if (status === 402 || dailyCap || errString.includes("payment required") || errString.includes("insufficient credits")) {
      return new LLMError(LLM_ERRORS.PROVIDER_QUOTA_EXHAUSTED, error.message, provider);
    }
    if (status === 429 || errString.includes("rate limit") || errString.includes("too many requests")) {
      return new LLMError(LLM_ERRORS.PROVIDER_RATE_LIMIT, error.message, provider);
    }
    if (status === 401 || status === 403 || errString.includes("auth") || errString.includes("key")) {
      return new LLMError(LLM_ERRORS.PROVIDER_AUTH_ERROR, error.message, provider);
    }
    if (status >= 500 || errString.includes("server error") || errString.includes("internal error")) {
      return new LLMError(LLM_ERRORS.PROVIDER_SERVER_ERROR, error.message, provider);
    }
    if (error.name === "AbortError" || errString.includes("timeout")) {
      return new LLMError(LLM_ERRORS.PROVIDER_TIMEOUT, error.message, provider);
    }
    if (errString.includes("context length") || errString.includes("maximum context length") || errString.includes("too large")) {
      return new LLMError(LLM_ERRORS.CONTEXT_TOO_LARGE, error.message, provider);
    }
    return new LLMError(LLM_ERRORS.UNKNOWN_LLM_ERROR, error.message, provider);
  }

    // Rate-limit / token-budget helpers
  _getNextPrimaryModel() {
    if (this.primaryModels.length === 0) return "";
    const model = this.primaryModels[this.primaryModelIndex % this.primaryModels.length];
    this.primaryModelIndex++;
    return model;
  }

  _recordTokens(modelName, tokens) {
    const now = Date.now();
    const bucket = (this.tokenBuckets.get(modelName) || []).filter(e => now - e.ts < 60000);
    bucket.push({ ts: now, tokens });
    this.tokenBuckets.set(modelName, bucket);
  }

  async _waitForTokenBucket(modelName, estTotalTokens) {
    if (estTotalTokens > this.MAX_TPM) {
      throw new LLMError(
        LLM_ERRORS.CONTEXT_TOO_LARGE,
        `Request estimated total tokens (${estTotalTokens}) exceeds LLM_MAX_TPM (${this.MAX_TPM})`,
        this.primaryProvider
      );
    }
    while (true) {
      const now = Date.now();
      const bucket = (this.tokenBuckets.get(modelName) || []).filter(e => now - e.ts < 60000);
      this.tokenBuckets.set(modelName, bucket);
      const used = bucket.reduce((sum, e) => sum + e.tokens, 0);
      if (used + estTotalTokens <= this.MAX_TPM || bucket.length === 0) {
        break;
      }
      const waitMs = Math.max(250, 60000 - (now - bucket[0].ts) + 100);
      console.log(`[LLMProvider][${modelName}] Token bucket ${used}+${estTotalTokens}/${this.MAX_TPM} TPM. Waiting ${waitMs}ms...`);
      await this._sleep(waitMs);
    }
  }

  _parseRetryAfterMs(errorMessage) {
    if (!errorMessage) return null;
    const msMatch = errorMessage.match(/try again in\s+([\d.]+)\s*ms/i);
    if (msMatch) return Math.ceil(parseFloat(msMatch[1])) + 200;
    const mMatch = errorMessage.match(/try again in\s+(\d+)m([\d.]+)s/i);
    if (mMatch) return (parseInt(mMatch[1], 10) * 60 + parseFloat(mMatch[2])) * 1000 + 250;
    const sMatch = errorMessage.match(/try again in\s+([\d.]+)\s*s/i);
    if (sMatch) return Math.ceil(parseFloat(sMatch[1]) * 1000) + 250;
    return null;
  }

  async _executeWithTimeoutAndRetry(model, systemPrompt, userPrompt, providerName, maxRetries, maxTokens = 2500) {
    let attempt = 0;
    
    while (attempt <= maxRetries) {
      attempt++;
      const abortController = new AbortController();
      const timeout = setTimeout(() => abortController.abort(), this.PROVIDER_TIMEOUT_MS[providerName] || this.REQUEST_TIMEOUT_MS);
      
      try {
        const { text, finishReason, usage } = await generateText({
          model: model,
          system: systemPrompt,
          prompt: userPrompt,
          temperature: 0.1,
          maxTokens,
          abortSignal: abortController.signal
        });
        
        clearTimeout(timeout);
        
        if (!text || text.trim() === "") {
          throw new LLMError(LLM_ERRORS.EMPTY_LLM_RESPONSE, "LLM returned empty response", providerName);
        }
        
        return { text, finishReason: finishReason || "stop", usage: usage || null };
      } catch (error) {
        clearTimeout(timeout);
        const classifiedError = error instanceof LLMError ? error : this._classifyError(error, providerName);
        const statusStr = error.statusCode || error.status || "N/A";
        console.warn(`[LLMProvider][${providerName}] HTTP Status: ${statusStr} | Error: ${error.message || error}`);
        
        // Don't retry quota exhausted, auth errors, or context too large
        if (classifiedError.type === LLM_ERRORS.PROVIDER_QUOTA_EXHAUSTED ||
            classifiedError.type === LLM_ERRORS.PROVIDER_AUTH_ERROR || 
            classifiedError.type === LLM_ERRORS.CONTEXT_TOO_LARGE) {
          throw classifiedError;
        }
        
        if (attempt <= maxRetries) {
          const parsedRetryMs = classifiedError.type === LLM_ERRORS.PROVIDER_RATE_LIMIT
            ? this._parseRetryAfterMs(error.message)
            : null;
          const backoff = parsedRetryMs ?? (Math.pow(2, attempt) * 1000);
          console.warn(`[LLMProvider][${providerName}] Attempt ${attempt} failed: ${classifiedError.type}. Retrying in ${backoff}ms...`);
          await this._sleep(backoff);
        } else {
          throw classifiedError;
        }
      }
    }
  }

  async _processQueue() {
    if (this.isProcessingQueue) return;
    this.isProcessingQueue = true;

    while (this.queue.length > 0) {
      const task = this.queue.shift();
      const startTime = Date.now();
      
      const maxTokens = task.maxTokens || parseInt(process.env.LLM_MAX_OUTPUT_TOKENS ?? "2500", 10);
      const inputTokens = Math.ceil((task.systemPrompt.length + task.userPrompt.length) / 4);
      const activePrimaryModel = this._getNextPrimaryModel();
      console.log(`[LLM][${task.ticker}] Starting request. Provider: ${this.primaryProvider}, Model: ${activePrimaryModel}, InputTokens: ~${inputTokens}, MaxOutputTokens: ${maxTokens}`);
      
      let resultObj = null;
      let providerUsed = this.primaryProvider;
      let modelUsed = activePrimaryModel;
      let fallbackUsed = false;
      let finalError = null;

      const attempts = [{ provider: this.primaryProvider, model: activePrimaryModel }, ...this.chain];
      for (let i = 0; i < attempts.length; i++) {
        const { provider, model } = attempts[i];
        if (this._isExhausted(provider)) {
          console.warn(`[LLM][${task.ticker}] ${provider} is out of quota until ${new Date(this.exhaustedUntil[provider]).toISOString()}. Skipping.`);
          finalError = finalError || new LLMError(LLM_ERRORS.PROVIDER_QUOTA_EXHAUSTED, `${provider} out of quota`, provider);
          continue;
        }
        providerUsed = provider;
        modelUsed = model;
        fallbackUsed = i > 0;
        try {
          if (i === 0) await this._waitForTokenBucket(model, inputTokens + maxTokens);
          resultObj = await this._executeWithTimeoutAndRetry(
            this._getProviderClient(provider, model),
            task.systemPrompt,
            task.userPrompt,
            provider,
            this.MAX_RETRIES,
            maxTokens
          );
          if (i === 0) this._recordTokens(model, inputTokens + Math.ceil(resultObj.text.length / 4));
          if (this.providerHealth[provider]) this.providerHealth[provider].lastSuccessAt = new Date().toISOString();
          finalError = null;
          break;
        } catch (err) {
          this._markFailure(provider, err);
          finalError = err;
          if (err.type === LLM_ERRORS.CONTEXT_TOO_LARGE) break;
          const next = attempts.slice(i + 1).find((a) => !this._isExhausted(a.provider));
          if (next) console.warn(`[LLM][${task.ticker}] ${provider} failed (${err.type || err.message}). Falling back to ${next.provider}.`);
        }
      }

      const durationMs = Date.now() - startTime;
      
      if (finalError) {
        console.error(`[LLM][${task.ticker}] provider=${providerUsed} model=${modelUsed} inputTokens=~${inputTokens} durationMs=${durationMs} error=${finalError.type}`);
        task.reject(finalError);
      } else {
        const text = resultObj.text;
        const finishReason = resultObj.finishReason;
        const outputTokens = Math.ceil(text.length / 4);
        console.log(`[LLM][${task.ticker}] provider=${providerUsed} model=${modelUsed} inputTokens=~${inputTokens} outputTokens=~${outputTokens} finish_reason=${finishReason} durationMs=${durationMs} status=success`);
        
        task.resolve({
          text,
          provider: providerUsed,
          fallbackUsed,
          metadata: {
            durationMs,
            inputTokens,
            outputTokens,
            finishReason,
            model: modelUsed
          }
        });
      }

      // Mandatory 60-second delay between tasks
      if (this.queue.length > 0) {
        console.log(`[LLMProvider] Waiting ${this.DELAY_MS}ms before next request...`);
        await this._sleep(this.DELAY_MS);
      }
    }

    this.isProcessingQueue = false;
  }

  generate(systemPrompt, userPrompt, ticker = "UNKNOWN", options = {}) {
    return new Promise((resolve, reject) => {
      this.queue.push({
        systemPrompt,
        userPrompt,
        ticker,
        maxTokens: options.maxTokens,
        resolve,
        reject
      });
      
      // Start processing if not already running
      if (!this.isProcessingQueue) {
        this._processQueue();
      }
    });
  }
}

export default new LLMProvider();
