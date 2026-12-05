from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 1.0


class FetchError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _is_retryable(exc: httpx.HTTPError) -> bool:
    # Timeouts, resets and 5xx responses are transient upstream conditions;
    # everything else (404, 403, ...) will not change on a retry.
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


@dataclass(frozen=True)
class RawDocument:
    url: str
    content: str
    retrieved_at: datetime
    content_type: str | None = None

    def json(self) -> Any:
        return json.loads(self.content)


class FetchClient:
    def __init__(
        self,
        cache_dir: Path,
        *,
        cache_ttl: int = 86400,
        no_cache: bool = False,
        timeout: float = 20.0,
    ) -> None:
        self.cache_dir = cache_dir
        self.cache_ttl = cache_ttl
        self.no_cache = no_cache
        self.timeout = timeout
        self.headers = {
            "User-Agent": "models-pricing/0.1 (+https://github.com/)",
            "Accept": "text/html,application/json,text/plain;q=0.9,*/*;q=0.8",
        }

    def get_text(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        timeout: float | None = None,
    ) -> RawDocument:
        return self._request(url, headers=headers, cache_key=cache_key, timeout=timeout)

    def post_form(
        self,
        url: str,
        data: dict[str, str],
        *,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        timeout: float | None = None,
    ) -> RawDocument:
        # The URL alone does not identify a POST response, so the cache key
        # also covers the form body.
        key = cache_key or f"{url}\n{json.dumps(data, sort_keys=True)}"
        return self._request(url, data=data, headers=headers, cache_key=key, timeout=timeout)

    def _request(
        self,
        url: str,
        *,
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        timeout: float | None = None,
    ) -> RawDocument:
        key = cache_key or url
        cached = self._read_cache(url, key)
        if cached is not None:
            return cached

        request_headers = {**self.headers, **(headers or {})}
        timeout_value = self.timeout if timeout is None else timeout
        for attempt in range(1, _RETRY_ATTEMPTS + 1):
            try:
                with httpx.Client(timeout=timeout_value, follow_redirects=True) as client:
                    if data is None:
                        response = client.get(url, headers=request_headers)
                    else:
                        response = client.post(url, data=data, headers=request_headers)
                    response.raise_for_status()
                break
            except httpx.HTTPError as exc:
                if attempt >= _RETRY_ATTEMPTS or not _is_retryable(exc):
                    status_code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                    raise FetchError(f"failed to fetch {url}: {exc}", status_code=status_code) from exc
                time.sleep(_RETRY_BACKOFF_SECONDS * attempt)

        # Documents keep the requested URL rather than the post-redirect one:
        # plugins identify documents by the URLs they declare, and providers
        # move docs between hosts (platform.minimaxi.com -> platform.minimax.cn).
        document = RawDocument(
            url=url,
            content=response.text,
            retrieved_at=datetime.now(UTC),
            content_type=response.headers.get("content-type"),
        )
        self._write_cache(key, document)
        return document

    def get_json(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        cache_key: str | None = None,
        timeout: float | None = None,
    ) -> RawDocument:
        request_headers = {"Accept": "application/json", **(headers or {})}
        document = self.get_text(url, headers=request_headers, cache_key=cache_key, timeout=timeout)
        document.json()
        return document

    def _cache_path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def _read_cache(self, url: str, key: str) -> RawDocument | None:
        if self.no_cache:
            return None
        path = self._cache_path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            retrieved_at = datetime.fromisoformat(payload["retrieved_at"])
        except (OSError, KeyError, ValueError, json.JSONDecodeError):
            return None
        age = datetime.now(UTC) - retrieved_at
        if age.total_seconds() > self.cache_ttl:
            return None
        return RawDocument(
            url=url,
            content=payload["content"],
            retrieved_at=retrieved_at,
            content_type=payload.get("content_type"),
        )

    def _write_cache(self, key: str, document: RawDocument) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "url": document.url,
            "retrieved_at": document.retrieved_at.isoformat(),
            "content_type": document.content_type,
            "content": document.content,
        }
        self._cache_path(key).write_text(json.dumps(payload), encoding="utf-8")
