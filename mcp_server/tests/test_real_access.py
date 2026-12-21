"""Exercise the real adapter's request boundary without contacting production."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from mcp_server.real_access import P0RealAccess, RealSnapshotAccess


def test_real_adapter_uses_one_read_only_route_and_filters_fields(tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("WEB_USERNAME=tester\nWEB_PASSWORD=dummy\n", encoding="utf-8")
    access = RealSnapshotAccess(port=18764, env_file=env_file)

    class Response:
        status = 200

        def read(self, _size):
            return json.dumps({"data": {"600519.SH": {"price": 123.0, "ts": 1,
                                                          "private_field": "never return"}}}).encode()

    class Connection:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("127.0.0.1", 18764, 5)

        def request(self, method, path, headers):
            assert method == "GET"
            assert path == "/api/realtime/raw?codes=600519.SH"
            assert headers["Authorization"].startswith("Basic ")

        def getresponse(self):
            return Response()

        def close(self):
            pass

    with patch("mcp_server.real_access.http.client.HTTPConnection", Connection):
        result = access.stock_quote("600519.sh")
    assert result["data_kind"] == "REAL"
    assert result["quote"] == {"price": 123.0, "ts": 1}
    assert result["recent_within_5m"] is False


def test_real_adapter_rejects_noncanonical_symbol_before_network(tmp_path) -> None:
    access = RealSnapshotAccess(env_file=tmp_path / ".env")
    with patch("mcp_server.real_access.http.client.HTTPConnection") as opening:
        with pytest.raises(ValueError):
            access.stock_quote("600519.SH,000001.SZ")
        opening.assert_not_called()


def test_candidate_p0_client_builds_only_bounded_read_paths(tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("WEB_USERNAME=tester\nWEB_PASSWORD=dummy\n", encoding="utf-8")
    access = P0RealAccess(port=18764, env_file=env_file)
    paths = []

    class Response:
        status = 200
        def read(self, _size):
            return b'{"data_kind":"MOCK"}'

    class Connection:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("127.0.0.1", 18764, 5)
        def request(self, method, path, headers):
            assert method == "GET" and headers["Authorization"].startswith("Basic ")
            paths.append(path)
        def getresponse(self):
            return Response()
        def close(self):
            pass

    with patch("mcp_server.real_access.http.client.HTTPConnection", Connection):
        access.status()
        access.market()
        access.history("industry", 15, ["MOCK行业"], 16)
        access.quotes(["600001.sh", "510300.SH"])
        with pytest.raises(ValueError):
            access.quotes(["600001.SH"] * 9)
        with pytest.raises(ValueError):
            access.history("industry", 61)
    assert paths == ["/api/mcp/status", "/api/mcp/market",
                     "/api/mcp/history?kind=industry&minutes=15&names=MOCK%E8%A1%8C%E4%B8%9A&limit=16",
                     "/api/mcp/quotes?codes=600001.SH&codes=510300.SH"]


@pytest.mark.parametrize("status,payload,error", [
    (503, b"{}", "HTTP 503"),
    (200, b"{" * 65537, "exceeded"),
    (200, b"not-json", "Unexpected"),
])
def test_candidate_p0_client_rejects_faults_without_fallback(tmp_path, status, payload, error):
    env_file = tmp_path / ".env"
    env_file.write_text("WEB_USERNAME=tester\nWEB_PASSWORD=dummy\n", encoding="utf-8")
    access = P0RealAccess(port=18764, env_file=env_file)

    class Response:
        def __init__(self):
            self.status = status
        def read(self, size):
            return payload[:size]

    class Connection:
        def __init__(self, *_args, **_kwargs):
            pass
        def request(self, method, path, headers):
            assert method == "GET" and path == "/api/mcp/status"
        def getresponse(self):
            return Response()
        def close(self):
            pass

    with patch("mcp_server.real_access.http.client.HTTPConnection", Connection):
        with pytest.raises(RuntimeError, match=error):
            access.status()


def test_raw_preview_one_get_only():
    import time
    from mcp_server.real_access import RawBatchPreview

    paths = []
    def get(path):
        paths.append(path)
        return {"ok": True, "data_kind": "MOCK", "data": {
            "600001.SH": dict(price=2, prev_close=1.9, ts=time.time(), private="hidden", amount=9),
            "600002.SH": dict(price=1, prev_close=2, ts=time.time()-400)}}

    adapter = RawBatchPreview(get)
    for invalid in ([], ["000001.SH"], ["510300.SH"], ["600001.SH", "600001.sh"], ["6"]*4):
        with pytest.raises(ValueError):
            adapter.read(invalid)
    result = adapter.read(["600001.SH", "600002.SH"])
    assert result["data_kind"] == "MOCK" and not result["live"]
    assert set(result["rows"][0]["quote"]) == {"price", "prev_close", "ts"}
    assert result["rows"][1]["quote"] is None
    with pytest.raises(RuntimeError, match="rate limit"):
        adapter.read(["600001.SH"])
    assert paths == ["/api/realtime/raw?codes=600001.SH%2C600002.SH"]
