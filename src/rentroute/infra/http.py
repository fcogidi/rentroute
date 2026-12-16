from __future__ import annotations

import json
import math
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..api.errors import HttpError, redact_text, redact_url
from ..api.protocols import Pacer, Sleeper
from .clock import ThreadSleeper
from .pacing import endpoint_key

_OPENER = Callable[..., Any]
_SENSITIVE_HEADER = {
    "authorization",
    "cookie",
    "x-api-key",
    "x-realtyapi-key",
    "api-key",
    "apikey",
    "token",
}
_TRANSIENT = {429, 500, 502, 503, 504}


def _sensitive_header(name: str) -> bool:
    lowered = name.lower()
    return (
        lowered in _SENSITIVE_HEADER
        or "key" in lowered
        or "token" in lowered
        or "secret" in lowered
    )


def _origin(parts: Any) -> tuple[str, str, int | None]:
    return (parts.scheme.lower(), (parts.hostname or "").lower(), parts.port)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep credentials on the original origin and reject insecure redirects."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is None:
            return None
        original = urlsplit(req.full_url)
        target = urlsplit(redirected.full_url)
        if target.scheme.casefold() not in {"http", "https"}:
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                "refusing redirect to unsupported scheme",
                headers,
                fp,
            )
        if original.scheme.casefold() == "https" and target.scheme.casefold() != "https":
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                "refusing redirect from HTTPS to insecure URL",
                headers,
                fp,
            )
        if _origin(original) != _origin(target):
            redirected.headers = {
                name: value
                for name, value in redirected.headers.items()
                if not _sensitive_header(name)
            }
        return redirected


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    return value


def _reject_constant(text: str) -> None:
    raise ValueError(f"invalid JSON constant {text}")


class HttpClient:
    """Synchronous standard-library JSON HTTP transport."""

    def __init__(
        self,
        user_agent: str,
        *,
        timeout: float = 30.0,
        retries: int = 2,
        sleeper: Sleeper | None = None,
        opener: _OPENER | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.retries = retries
        self.sleeper = sleeper or ThreadSleeper()
        self._opener = opener or urllib.request.build_opener(_SafeRedirectHandler()).open

    def get_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        timeout: float | None = None,
        retries: int | None = None,
        pacer: Pacer | None = None,
        min_interval: float = 0.0,
    ) -> Any:
        request_url = _with_params(url, params)
        request_headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json",
        }
        if headers:
            request_headers.update(dict(headers))

        secrets = _secrets(request_url, request_headers)
        safe_url = redact_url(request_url)
        attempts = self.retries if retries is None else retries
        request_timeout = self.timeout if timeout is None else timeout

        for attempt in range(attempts + 1):
            if pacer is not None:
                pacer.wait(endpoint_key(request_url), min_interval)
            request = urllib.request.Request(request_url, headers=request_headers)
            try:
                with self._opener(request, timeout=request_timeout) as response:
                    raw = response.read()
                try:
                    return json.loads(
                        raw.decode("utf-8"),
                        parse_constant=_reject_constant,
                        parse_float=_finite_float,
                    )
                except (UnicodeDecodeError, ValueError) as exc:
                    raise HttpError(0, f"invalid JSON response: {exc}", safe_url) from None
            except urllib.error.HTTPError as exc:
                try:
                    body = exc.read().decode("utf-8", "replace")
                except OSError:
                    body = ""
                safe_body = redact_text(body, secrets) or redact_text(str(exc.reason), secrets)
                if exc.code in _TRANSIENT and attempt < attempts:
                    delay = _retry_delay(
                        attempt, exc.headers.get("Retry-After") if exc.headers else None
                    )
                    self.sleeper.sleep(delay)
                    continue
                raise HttpError(exc.code, safe_body, safe_url) from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                reason = redact_text(str(getattr(exc, "reason", exc)), secrets)
                if attempt < attempts:
                    self.sleeper.sleep(_retry_delay(attempt, None))
                    continue
                raise HttpError(0, reason, safe_url) from None
        raise HttpError(0, "request failed after retries", safe_url)


def _with_params(url: str, params: Mapping[str, str] | None) -> str:
    if not params:
        return url
    parts = urlsplit(url)
    existing = parse_qsl(parts.query, keep_blank_values=True)
    pairs = existing + [(str(key), str(value)) for key, value in params.items()]
    return urlunsplit(parts._replace(query=urlencode(pairs)))


def _secrets(url: str, headers: Mapping[str, str]) -> tuple[str, ...]:
    values: list[str] = []
    for name, value in headers.items():
        if _sensitive_header(name) and value:
            values.append(str(value))
    for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True):
        lowered = key.lower()
        if value and (
            "key" in lowered or "token" in lowered or "secret" in lowered or "password" in lowered
        ):
            values.append(value)
    return tuple(dict.fromkeys(values))


def _retry_delay(attempt: int, retry_after: str | None) -> float:
    if retry_after:
        value = retry_after.strip()
        try:
            return min(max(float(value), 0.0), 60.0)
        except ValueError:
            pass
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            delta = (when - datetime.now(UTC)).total_seconds()
            return min(max(delta, 0.0), 60.0)
        except (TypeError, ValueError, OverflowError):
            pass
    return min(float(2**attempt), 15.0)
