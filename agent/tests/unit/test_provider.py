from unittest.mock import MagicMock, patch

import pytest

from acutrader_agent.llm import provider


def _resp(status_code, body):
    r = MagicMock()
    r.status_code = status_code
    r.json.return_value = body
    r.text = str(body)
    return r


def test_null_content_is_treated_as_empty_not_a_crash():
    """Regression: some providers return choices[0].message.content = null (not missing).
    .get('content', '') doesn't catch that — only .get('content') or '' does."""
    body = {"choices": [{"message": {"content": None}}]}
    with patch("httpx.post", return_value=_resp(200, body)):
        with pytest.raises(provider.LLMError):
            provider._call("http://fake", "key", "model", "sys", "user")


def test_normal_content_passes_through():
    body = {"choices": [{"message": {"content": "hello"}}]}
    with patch("httpx.post", return_value=_resp(200, body)):
        assert provider._call("http://fake", "key", "model", "sys", "user") == "hello"
