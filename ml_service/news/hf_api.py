"""Hosted stand-ins for the local FinBERT and sentence-embedding models.

They call Hugging Face's Inference API instead of loading PyTorch models, so the agent fits
small hosts (Render's free tier has 512 MB of RAM; the local models need about 1.5-2 GB).
Each class has the same interface as the local object it replaces, so the scoring code in
sentiment.py and embeddings.py does not change:

- HostedFinBERT()(texts)            -> [[{"label": ..., "score": ...}, ...], ...]   (like pipeline(top_k=None))
- HostedEmbeddings().encode(texts)  -> numpy array of shape (len(texts), dim)       (like SentenceTransformer)

Which implementation is used is decided by model_mode() below.
"""
import os
import time

import httpx
import numpy as np

HF_API_BASE = os.getenv("HF_INFERENCE_BASE_URL", "https://router.huggingface.co/hf-inference/models")
FINBERT_MODEL = "ProsusAI/finbert"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
_BATCH = int(os.getenv("HF_INFERENCE_BATCH_SIZE", "32"))
_TIMEOUT = float(os.getenv("HF_INFERENCE_TIMEOUT_SECONDS", "60"))
_RETRIES = 3


def model_mode() -> str:
    """'local' (load the models with PyTorch) or 'hf_api' (call the hosted API).

    NEWS_MODELS=local|hf_api forces one. Otherwise local is used when PyTorch is installed,
    which keeps local runs unchanged, and the hosted API is used when it is not (the slim
    install on Render).
    """
    forced = os.getenv("NEWS_MODELS", "").strip().lower()
    if forced in ("local", "hf_api"):
        return forced
    try:
        import torch  # noqa: F401
        return "local"
    except ImportError:
        return "hf_api"


def _post(model: str, path: str, payload: dict):
    token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACEHUB_API_TOKEN")
    if not token:
        raise RuntimeError("HF_TOKEN is not set; it is required when NEWS_MODELS=hf_api (no local PyTorch).")
    url = f"{HF_API_BASE}/{model}{path}"
    last_error = None
    for attempt in range(1, _RETRIES + 1):
        try:
            resp = httpx.post(url, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=_TIMEOUT)
        except httpx.HTTPError as e:
            last_error = str(e)
        else:
            if resp.status_code == 200:
                return resp.json()
            last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
            # 503 = model loading on the provider, 429 = rate limited: both clear with a wait.
            if resp.status_code not in (429, 503) and resp.status_code < 500:
                break
        time.sleep(2 * attempt)
    raise RuntimeError(f"Hugging Face Inference API call to {model} failed: {last_error}")


class HostedFinBERT:
    model_name = FINBERT_MODEL

    def __call__(self, texts):
        out = []
        for i in range(0, len(texts), _BATCH):
            batch = texts[i:i + _BATCH]
            result = _post(FINBERT_MODEL, "", {"inputs": batch, "parameters": {"top_k": 3}})
            # A single input can come back as a flat list of label dicts.
            if result and isinstance(result[0], dict):
                result = [result]
            out.extend(result)
        return out


class HostedEmbeddings:
    model_name = EMBEDDING_MODEL

    def encode(self, texts, convert_to_numpy=True, **_kwargs):
        vectors = []
        for i in range(0, len(texts), _BATCH):
            batch = texts[i:i + _BATCH]
            result = _post(EMBEDDING_MODEL, "/pipeline/feature-extraction", {"inputs": batch})
            for vec in result:
                arr = np.asarray(vec, dtype=np.float32)
                # Token-level output (tokens x dim) is mean-pooled, as sentence-transformers does.
                if arr.ndim == 2:
                    arr = arr.mean(axis=0)
                vectors.append(arr)
        return np.vstack(vectors) if vectors else np.zeros((0, 384), dtype=np.float32)
