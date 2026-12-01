from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

from models_pricing.core.fetch import FetchClient, FetchError

URL = "https://example.com/data"


def _response(url: str, status_code: int = 200, text: str = "payload") -> httpx.Response:
    return httpx.Response(status_code, request=httpx.Request("GET", url), text=text)


def _client_factory(behaviour: list[Exception | httpx.Response], calls: list[int]) -> type:
    class FakeClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

        def get(self, url: str, **kwargs: object) -> httpx.Response:
            calls.append(1)
            result = behaviour[min(len(calls), len(behaviour)) - 1]
            if isinstance(result, Exception):
                raise result
            result.request = httpx.Request("GET", url)
            return result

    return FakeClient


def test_fetch_client_retries_transient_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    behaviour: list[Exception | httpx.Response] = [
        httpx.ReadTimeout("timed out", request=httpx.Request("GET", URL)),
        httpx.ConnectError("reset", request=httpx.Request("GET", URL)),
        _response(URL),
    ]
    monkeypatch.setattr(httpx, "Client", _client_factory(behaviour, calls))
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)

    document = FetchClient(cache_dir=tmp_path / "cache", no_cache=True).get_text(URL)

    assert document.content == "payload"
    assert len(calls) == 3


def test_fetch_client_does_not_retry_client_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    behaviour: list[Exception | httpx.Response] = [_response(URL, status_code=404)]
    monkeypatch.setattr(httpx, "Client", _client_factory(behaviour, calls))
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)

    with pytest.raises(FetchError) as excinfo:
        FetchClient(cache_dir=tmp_path / "cache", no_cache=True).get_text(URL)

    assert len(calls) == 1
    assert excinfo.value.status_code == 404


def test_fetch_client_gives_up_after_retry_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    behaviour: list[Exception | httpx.Response] = [
        httpx.ReadTimeout("timed out", request=httpx.Request("GET", URL))
    ]
    monkeypatch.setattr(httpx, "Client", _client_factory(behaviour, calls))
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)

    with pytest.raises(FetchError):
        FetchClient(cache_dir=tmp_path / "cache", no_cache=True).get_text(URL)

    assert len(calls) == 3

def test_fetch_client_keeps_requested_url_after_redirect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    final_url = "https://mirror.example.com/data"

    class RedirectedClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def __enter__(self) -> RedirectedClient:
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

        def get(self, url: str, **kwargs: object) -> httpx.Response:
            return _response(final_url)

    monkeypatch.setattr(httpx, "Client", RedirectedClient)
    client = FetchClient(cache_dir=tmp_path / "cache")

    fetched = client.get_text(URL)
    cached = client.get_text(URL)

    assert fetched.url == URL
    assert cached.url == URL
