from __future__ import annotations

import importlib.metadata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

from .context import PROVIDER_API_VERSION, ProviderContext, ProviderMetadata
from .errors import (
    ConfigurationError,
    DuplicateProviderError,
    ProviderCompatibilityError,
    ProviderError,
    ProviderImportError,
    ProviderNotFoundError,
)
from .protocols import Geocoder, ListingSource, Router

ENTRY_POINT_GROUPS = {
    "sources": "rentroute.sources",
    "geocoders": "rentroute.geocoders",
    "routers": "rentroute.routers",
}
_REQUIRED_METHOD = {"sources": "fetch", "geocoders": "geocode", "routers": "plan"}


@dataclass(frozen=True)
class ProviderInfo:
    kind: str
    name: str
    metadata: ProviderMetadata | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "metadata": self.metadata.to_dict() if self.metadata else None,
            "error": self.error,
        }


def _entry_points(kind: str) -> list[importlib.metadata.EntryPoint]:
    group = ENTRY_POINT_GROUPS[kind]
    return sorted(
        importlib.metadata.entry_points(group=group),
        key=lambda item: (item.name, item.value),
    )


def _read_metadata(kind: str, entry: importlib.metadata.EntryPoint) -> tuple[Any, ProviderMetadata]:
    try:
        factory = entry.load()
    except Exception as exc:
        raise ProviderImportError(f"could not load {kind[:-1]} {entry.name!r}: {exc}") from exc
    try:
        metadata = getattr(factory, "metadata", None)
    except Exception as exc:
        raise ProviderImportError(
            f"could not read {kind[:-1]} metadata for {entry.name!r}: {exc}"
        ) from exc
    if not isinstance(metadata, ProviderMetadata):
        raise ProviderCompatibilityError(
            f"{kind[:-1]} {entry.name!r} does not expose ProviderMetadata"
        )
    if metadata.name != entry.name:
        raise ProviderCompatibilityError(
            f"entry point {entry.name!r} exposes provider name {metadata.name!r}"
        )
    if not metadata.name or metadata.name != metadata.name.lower():
        raise ProviderCompatibilityError(
            f"{kind[:-1]} {entry.name!r} must use a lowercase provider name"
        )
    if metadata.api_version != PROVIDER_API_VERSION:
        raise ProviderCompatibilityError(
            f"{kind[:-1]} {entry.name!r} supports provider API "
            f"{metadata.api_version}, expected {PROVIDER_API_VERSION}"
        )
    if not isinstance(metadata.description, str) or not metadata.description.strip():
        raise ProviderCompatibilityError(
            f"{kind[:-1]} {entry.name!r} must have a string description"
        )
    return factory, metadata


def list_providers(kind: str | None = None) -> tuple[ProviderInfo, ...]:
    """List providers from metadata, isolating broken optional providers."""
    kinds = [kind] if kind is not None else list(ENTRY_POINT_GROUPS)
    if any(item not in ENTRY_POINT_GROUPS for item in kinds):
        raise ValueError(f"unknown provider kind {kind!r}")
    infos: list[ProviderInfo] = []
    for current_kind in kinds:
        for entry in _entry_points(current_kind):
            try:
                _, metadata = _read_metadata(current_kind, entry)
                infos.append(ProviderInfo(current_kind, entry.name, metadata=metadata))
            except ProviderError as exc:
                infos.append(ProviderInfo(current_kind, entry.name, error=str(exc)))
    return tuple(infos)


def load_provider(kind: str, name: str) -> tuple[Any, ProviderMetadata]:
    if kind not in ENTRY_POINT_GROUPS:
        raise ValueError(f"unknown provider kind {kind!r}")
    matches = [entry for entry in _entry_points(kind) if entry.name == name]
    if not matches:
        available = ", ".join(sorted({entry.name for entry in _entry_points(kind)})) or "none"
        raise ProviderNotFoundError(f"unknown {kind[:-1]} {name!r}; installed: {available}")
    if len(matches) > 1:
        raise DuplicateProviderError(
            f"duplicate {kind[:-1]} name {name!r}: " + ", ".join(entry.value for entry in matches)
        )
    return _read_metadata(kind, matches[0])


def instantiate_provider(
    kind: str,
    factory: Any,
    metadata: ProviderMetadata,
    context: ProviderContext,
    options: Mapping[str, Any],
) -> Any:
    if context.provider_api_version != PROVIDER_API_VERSION:
        raise ProviderCompatibilityError(
            f"provider API {context.provider_api_version} is not supported; "
            f"expected {PROVIDER_API_VERSION}"
        )
    if not callable(factory):
        raise ProviderCompatibilityError(f"{kind[:-1]} {metadata.name!r} is not callable")
    try:
        instance = factory(context, **dict(options))
    except ProviderError:
        raise
    except TypeError as exc:
        known_options = set(metadata.config) | set(metadata.optional_config) | set(metadata.env)
        unknown = sorted(set(options) - known_options)
        if unknown:
            accepted = ", ".join(sorted(known_options)) or "none"
            names = ", ".join(repr(name) for name in unknown)
            raise ConfigurationError(
                f"unknown {kind[:-1]} option {names} for {metadata.name!r}; "
                f"accepted options: {accepted}"
            ) from exc
        raise ConfigurationError(
            f"invalid configuration for {kind[:-1]} {metadata.name!r}: {exc}"
        ) from exc
    except ValueError as exc:
        raise ConfigurationError(
            f"invalid configuration for {kind[:-1]} {metadata.name!r}: {exc}"
        ) from exc
    method = _REQUIRED_METHOD[kind]
    if not callable(getattr(instance, method, None)):
        raise ProviderCompatibilityError(
            f"{kind[:-1]} {metadata.name!r} does not provide {method}()"
        )
    return instance


def create_provider(
    kind: str,
    name: str,
    context: ProviderContext,
    options: Mapping[str, Any] | None = None,
) -> Any:
    factory, metadata = load_provider(kind, name)
    return instantiate_provider(kind, factory, metadata, context, options or {})


def get_source(name: str, context: ProviderContext, **options: Any) -> ListingSource:
    return cast(ListingSource, create_provider("sources", name, context, options))


def get_geocoder(name: str, context: ProviderContext, **options: Any) -> Geocoder:
    return cast(Geocoder, create_provider("geocoders", name, context, options))


def get_router(name: str, context: ProviderContext, **options: Any) -> Router:
    return cast(Router, create_provider("routers", name, context, options))
