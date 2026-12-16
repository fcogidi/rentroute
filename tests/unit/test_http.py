from __future__ import annotations

import io
import json
import urllib.error
import urllib.request

import pytest

from rentroute.api.errors import HttpError
from rentroute.infra.http import HttpClient, _SafeRedirectHandler
from tests.helpers import FakeClock, FakePacer, FakeSleeper


class Response:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return self.body


def request_error(
    status: int, body: bytes, headers: dict[str, str] | None = None
) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://example.test/api",
        status,
        "error",
        headers or {},
        io.BytesIO(body),
    )


def test_invalid_json_is_http_error_without_retry() -> None:
    calls = 0

    def opener(request: urllib.request.Request, timeout: float = 0) -> Response:
        nonlocal calls
        calls += 1
        return Response(b"not json")

    client = HttpClient("RentRoute/test", opener=opener)
    with pytest.raises(HttpError, match="invalid JSON"):
        client.get_json("https://example.test/api")
    assert calls == 1


def test_retry_after_and_pacing_apply_to_every_attempt() -> None:
    clock = FakeClock()
    sleeper = FakeSleeper(clock)
    pacer = FakePacer()
    responses = [
        request_error(429, b"slow down", {"Retry-After": "2"}),
        Response(json.dumps({"ok": True}).encode()),
    ]

    def opener(request: urllib.request.Request, timeout: float = 0) -> Response:
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = HttpClient("RentRoute/test", sleeper=sleeper, opener=opener)
    value = client.get_json("https://example.test/api", pacer=pacer, min_interval=3.5)
    assert value == {"ok": True}
    assert sleeper.sleeps == [2.0]
    assert pacer.calls == [
        ("https://example.test/api", 3.5),
        ("https://example.test/api", 3.5),
    ]


def test_credentials_and_sensitive_url_values_are_redacted() -> None:
    secret = "rt_secret_value"

    def opener(request: urllib.request.Request, timeout: float = 0) -> Response:
        raise request_error(401, f"bad key {secret} for token=abc".encode())

    client = HttpClient("RentRoute/test", retries=0, opener=opener)
    with pytest.raises(HttpError) as caught:
        client.get_json(
            "https://example.test/api?api_key=query-secret",
            headers={"x-realtyapi-key": secret},
        )
    rendered = str(caught.value)
    assert secret not in rendered
    assert "query-secret" not in caught.value.url
    assert "api_key=%5BREDACTED%5D" in caught.value.url
    assert "abc" not in caught.value.body


def test_redirect_handler_strips_credentials_across_origins_and_rejects_downgrade() -> None:
    handler = _SafeRedirectHandler()
    request = urllib.request.Request(
        "https://api.example.test/search",
        headers={"x-realtyapi-key": "secret-value", "Accept": "application/json"},
    )
    same = handler.redirect_request(
        request, None, 302, "Found", {}, "https://api.example.test/other"
    )
    assert same is not None
    assert "x-realtyapi-key" in {name.lower() for name in same.headers}
    other = handler.redirect_request(
        request, None, 302, "Found", {}, "https://other.example.test/next"
    )
    assert other is not None
    assert "x-realtyapi-key" not in {name.lower() for name in other.headers}
    assert "accept" in {name.lower() for name in other.headers}
    with pytest.raises(urllib.error.HTTPError, match="insecure"):
        handler.redirect_request(
            request, None, 302, "Found", {}, "http://api.example.test/downgrade"
        )


def test_non_finite_json_numbers_are_rejected() -> None:
    for body in (b'{"value": NaN}', b'{"value": Infinity}', b'{"value": 1e400}'):
        client = HttpClient(
            "RentRoute/test",
            retries=0,
            opener=lambda request, timeout=0, body=body: Response(body),
        )
        with pytest.raises(HttpError, match="invalid JSON"):
            client.get_json("https://example.test/api")
