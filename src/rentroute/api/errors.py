from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


class RentRouteError(Exception):
    """Base class for expected RentRoute failures."""


class ValidationError(RentRouteError):
    """A query, departure, or public argument is invalid."""


class RouteBudgetError(ValidationError):
    """A search would exceed its route-call cap."""


class ConfigurationError(RentRouteError):
    """Provider configuration or cache options are invalid."""


class ProviderError(RentRouteError):
    """A provider operation failed in an expected way."""


class ProviderNotFoundError(ProviderError):
    """No installed provider has the requested name."""


class DuplicateProviderError(ProviderError):
    """More than one installed provider uses the requested name."""


class ProviderImportError(ProviderError):
    """An installed provider could not be loaded."""


class ProviderCompatibilityError(ProviderError):
    """A provider does not satisfy the RentRoute provider contract."""


class HttpError(ProviderError):
    """A transport or HTTP response failed.

    ``url`` and ``body`` must already be redacted by the transport.
    """

    def __init__(self, status: int, body: str, url: str):
        self.status = status
        self.body = body
        self.url = url
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")


_SENSITIVE_KEY = re.compile(
    r"(?:api[_-]?key|apikey|key|token|secret|password|passwd|auth|cookie|credential)",
    re.IGNORECASE,
)


def redact_url(url: str) -> str:
    """Replace values of sensitive query parameters in a URL."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "[invalid URL]"
    if not parts.query:
        return url
    pairs = [
        (key, "[REDACTED]" if _SENSITIVE_KEY.search(key) else value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit(parts._replace(query=urlencode(pairs)))


def redact_text(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Remove explicit secret values and sensitive query values from text."""
    result = text
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        result = result.replace(secret, "[REDACTED]")
    return re.sub(
        r"(?i)(api[_-]?key|apikey|token|secret|password|authorization)"
        r"(\s*[:=]\s*)([^\s&\"',}]+)",
        r"\1\2[REDACTED]",
        result,
    )
