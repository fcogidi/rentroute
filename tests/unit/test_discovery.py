from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from rentroute import ProviderContext, ProviderMetadata
from rentroute.api.context import PROVIDER_API_VERSION
from rentroute.api.discovery import get_source, list_providers
from rentroute.api.errors import (
    ConfigurationError,
    DuplicateProviderError,
    ProviderCompatibilityError,
    ProviderImportError,
    ProviderNotFoundError,
)
from rentroute.composition import build_provider, default_context
from rentroute.infra.pacing import PROCESS_PACER
from tests.helpers import FakeHttp, make_context


class FakeEntry:
    def __init__(self, name: str, value: str, loaded: Any) -> None:
        self.name = name
        self.value = value
        self._loaded = loaded

    def load(self) -> Any:
        if isinstance(self._loaded, Exception):
            raise self._loaded
        return self._loaded


class HealthySource:
    metadata = ProviderMetadata(
        name="healthy",
        api_version=PROVIDER_API_VERSION,
        description="healthy test source",
    )

    def __init__(self, context: ProviderContext, **options: object) -> None:
        self.context = context
        self.options = options

    def fetch(self, query: object) -> list[object]:
        return []


def test_builtins_are_discoverable_through_entry_points() -> None:
    infos = list_providers()
    names = {(item.kind, item.name) for item in infos}
    assert ("sources", "realtorca") in names
    assert ("sources", "idealista") in names
    assert ("geocoders", "transitous") in names
    assert ("routers", "transitous") in names
    assert all(item.error is None for item in infos)


def test_broken_provider_is_isolated_and_duplicate_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broken = FakeEntry("broken", "x:Broken", ImportError("missing dependency"))
    healthy = FakeEntry("healthy", "x:Healthy", HealthySource)
    duplicate_one = FakeEntry("healthy", "x:One", HealthySource)
    duplicate_two = FakeEntry("healthy", "x:Two", HealthySource)

    def entry_points(*, group: str) -> list[FakeEntry]:
        if group == "rentroute.sources":
            return [broken, healthy, duplicate_one, duplicate_two]
        return []

    monkeypatch.setattr("rentroute.api.discovery.importlib.metadata.entry_points", entry_points)
    infos = list_providers("sources")
    assert any(item.name == "broken" and item.error for item in infos)
    assert any(item.name == "healthy" and item.error is None for item in infos)
    with pytest.raises(DuplicateProviderError):
        get_source("healthy", make_context())
    with pytest.raises(ProviderImportError):
        get_source("broken", make_context())


def test_provider_metadata_version_and_contract_fail_before_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class WrongVersion(HealthySource):
        metadata = ProviderMetadata(
            name="old",
            api_version=PROVIDER_API_VERSION + 1,
            description="old",
        )

    class MissingMethod:
        metadata = ProviderMetadata(
            name="badcontract",
            api_version=PROVIDER_API_VERSION,
            description="bad",
        )

        def __init__(self, context: ProviderContext, **options: object) -> None:
            pass

    entries = {
        "old": FakeEntry("old", "x:Old", WrongVersion),
        "badcontract": FakeEntry("badcontract", "x:Bad", MissingMethod),
    }

    def entry_points(*, group: str) -> list[FakeEntry]:
        return list(entries.values()) if group == "rentroute.sources" else []

    monkeypatch.setattr("rentroute.api.discovery.importlib.metadata.entry_points", entry_points)
    with pytest.raises(ProviderCompatibilityError, match="provider API"):
        get_source("old", make_context())
    with pytest.raises(ProviderCompatibilityError, match="fetch"):
        get_source("badcontract", make_context())


def test_composition_merges_metadata_environment_and_explicit_options() -> None:
    context = default_context(env={}, cache_dir="/tmp/rentroute-test-context")
    source = build_provider(
        "sources",
        "realtorca",
        context,
        env={"REALTYAPI_KEY": "from-env"},
    )
    assert source.api_key == "from-env"
    explicit = build_provider(
        "sources",
        "realtorca",
        context,
        {"api_key": "from-option"},
        env={"REALTYAPI_KEY": "from-env"},
    )
    assert explicit.api_key == "from-option"
    with pytest.raises(ConfigurationError, match="api_key"):
        build_provider("sources", "realtorca", context, env={})


def test_configuration_errors_are_typed() -> None:
    context = make_context(http=FakeHttp())
    with pytest.raises(ProviderNotFoundError, match="unknown"):
        get_source("not-installed", context)


def test_default_contexts_share_process_pacer(tmp_path: Path) -> None:
    first = default_context(env={}, cache_dir=tmp_path / "one")
    second = default_context(env={}, cache_dir=tmp_path / "two")
    assert first.pacer is PROCESS_PACER
    assert second.pacer is PROCESS_PACER


def test_malformed_provider_metadata_is_isolated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bad_metadata = ProviderMetadata(
        name="badmeta",
        api_version=PROVIDER_API_VERSION,
        description=None,  # type: ignore[arg-type]
    )
    bad_factory = type("BadFactory", (), {"metadata": bad_metadata})
    healthy = FakeEntry("healthy", "x:Healthy", HealthySource)
    bad = FakeEntry("badmeta", "x:Bad", bad_factory)

    def entry_points(*, group: str) -> list[FakeEntry]:
        return [bad, healthy] if group == "rentroute.sources" else []

    monkeypatch.setattr("rentroute.api.discovery.importlib.metadata.entry_points", entry_points)
    infos = list_providers("sources")
    assert any(item.name == "badmeta" and item.error for item in infos)
    assert any(item.name == "healthy" and item.error is None for item in infos)
