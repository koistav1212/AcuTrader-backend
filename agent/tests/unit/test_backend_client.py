from unittest.mock import MagicMock, patch

import pytest

from acutrader_agent.tools import backend_client


def _fake_response(status_code, json_body):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_body
    return resp


def test_get_news_returns_data_payload():
    with patch("httpx.get", return_value=_fake_response(200, {"success": True, "data": {"metadata": {}, "articles": [1, 2]}})):
        result = backend_client.get_news("NVDA", 7)
    assert result["articles"] == [1, 2]


def test_get_news_raises_on_non_200():
    with patch("httpx.get", return_value=_fake_response(500, {})):
        with pytest.raises(backend_client.BackendClientError):
            backend_client.get_news("NVDA", 7)


def test_get_history_returns_bar_list():
    bars = [{"date": "2026-12-01", "close": 100.0}, {"date": "2026-12-15", "close": 95.0}]
    with patch("httpx.get", return_value=_fake_response(200, {"success": True, "data": bars})):
        result = backend_client.get_history("NVDA")
    assert result == bars
