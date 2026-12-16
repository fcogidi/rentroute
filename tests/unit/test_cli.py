from __future__ import annotations

import io
import json
from decimal import Decimal

import jsonschema
import pytest

from rentroute import (
    Address,
    AreaUnit,
    Commute,
    GeoPoint,
    Listing,
    Money,
    ProviderError,
    RentPeriod,
    cli,
)
from rentroute.api.context import PROVIDER_API_VERSION, ProviderMetadata


class FakeSource:
    metadata = ProviderMetadata(
        name="fake",
        api_version=PROVIDER_API_VERSION,
        description="fake source",
        area_unit=AreaUnit.SQFT,
    )

    def __init__(self, listings: list[Listing]) -> None:
        self.listings = listings

    def fetch(self, query: object) -> list[Listing]:
        return list(self.listings)


class FakeGeocoder:
    def geocode(self, text: str) -> GeoPoint:
        return GeoPoint(text, 43.6452, -79.3816)


class FakeRouter:
    def plan(self, origin: GeoPoint, destination: GeoPoint, depart: object = None) -> Commute:
        return Commute(15 * 60, 0, ())


def fake_providers(monkeypatch: pytest.MonkeyPatch, listings: list[Listing]) -> None:
    def build(
        kind: str, name: str, context: object, options: object = None, *, env: object = None
    ) -> object:
        if kind == "sources":
            assert name == "fake"
            return FakeSource(listings)
        if kind == "geocoders":
            return FakeGeocoder()
        if kind == "routers":
            return FakeRouter()
        raise AssertionError(kind)

    monkeypatch.setattr("rentroute.cli.composition.build_provider", build)


def sample_listing(identifier: str = "1", **kwargs: object) -> Listing:
    values = dict(
        id=identifier,
        source="fake",
        address=Address(display="Calle Mayor 1, Madrid", country="ES"),
        lat=40.4,
        lon=-3.7,
        rent=Money(Decimal("1250"), "EUR", RentPeriod.MONTH),
        bedrooms=2,
        rooms_total=None,
        area_sqm=Decimal("50"),
    )
    values.update(kwargs)
    return Listing(**values)  # type: ignore[arg-type]


def test_cli_json_output_is_schema_valid_and_handles_unknowns(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_providers(monkeypatch, [sample_listing()])
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--limit",
            "1",
            "--cache-dir",
            str(tmp_path),
            "--json",
            "-",
            "--quiet",
        ],
        env={},
    )
    captured = capsys.readouterr()
    assert code == 0
    result = json.loads(captured.out)
    schema = json.loads(open("docs/schema/result-v1.json").read())
    jsonschema.validate(result, schema)
    assert result["kind"] == "search"
    assert result["attributions"] == []
    assert result["ranked"][0]["score_seconds"] == 900.0


def test_cli_table_displays_units_unknowns_and_exit_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    unknown = sample_listing(
        rent=Money.unknown(),
        bedrooms=None,
        rooms_total=None,
    )
    fake_providers(monkeypatch, [unknown, sample_listing("2")])
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--limit",
            "2",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "?" in out
    assert "sqft" in out
    assert "EUR" in out
    assert "1 = Sol (weight 1)" in out

    fake_providers(monkeypatch, [])
    code_empty = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    assert code_empty == 0
    assert "No listings matched." in capsys.readouterr().out


def test_cli_reports_argument_and_provider_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["search", "--source", "fake"], env={}) == 2
    assert "destination" in capsys.readouterr().err.lower()

    fake_providers(monkeypatch, [sample_listing()])
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--weight",
            "2",
            "--weight",
            "3",
            "--source",
            "fake",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    assert code == 2
    assert "weight" in capsys.readouterr().err

    def broken(*args: object, **kwargs: object) -> object:
        raise ProviderError("provider missing")

    monkeypatch.setattr("rentroute.cli.composition.build_provider", broken)
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    assert code == 1
    assert "provider missing" in capsys.readouterr().err


def test_cli_lists_providers_and_clears_cache(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["providers"], env={}) == 0
    assert "realtorca" in capsys.readouterr().out
    assert cli.main(["cache", "clear", "--cache-dir", str(tmp_path)], env={}) == 0
    assert "cleared" in capsys.readouterr().out.lower()


def test_cli_rejects_combined_cache_modes(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_providers(monkeypatch, [sample_listing()])
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--cache-dir",
            str(tmp_path),
            "--no-cache",
            "--cache-only",
            "--quiet",
        ],
        env={},
    )
    assert code == 1
    assert "cache-only" in capsys.readouterr().err


def test_cli_help_examples_and_usage_exit_codes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    assert cli.main([], env={}) == 0
    help_text = capsys.readouterr().out
    assert "search" in help_text and "providers" in help_text and "cache" in help_text
    assert cli.main(["search", "--help"], env={}) == 0
    search_help = capsys.readouterr().out
    assert "location and destinations:" in search_help
    assert "Union Station" in search_help
    assert "--details" in search_help
    assert "--no-color" in search_help
    assert "idealista" in search_help

    assert cli.main(["search", "--bogus"], env={}) == 2
    assert "unrecognized arguments" in capsys.readouterr().err

    assert cli.main(["cache"], env={}) == 2
    cache_err = capsys.readouterr().err
    assert "rentroute cache" in cache_err
    assert "Rank rental listings" not in cache_err

    fake_providers(monkeypatch, [sample_listing()])
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--depart",
            "09:00",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    assert code == 2
    assert "timezone" in capsys.readouterr().err.lower()

    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--destination",
            "Work",
            "--source",
            "fake",
            "--limit",
            "1",
            "--route-call-cap",
            "1",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    assert code == 2
    assert "route" in capsys.readouterr().err.lower()


def test_cli_details_shows_full_fields_and_missing_credentials_name_the_env_var(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    listing = sample_listing(
        url="https://example.com/listing/1",
        lat=40.4168,
        lon=-3.7038,
        address=Address(
            display="Calle Mayor 1",
            city="Madrid",
            region="MD",
            postal_code="28013",
            country="ES",
        ),
    )
    fake_providers(monkeypatch, [listing])
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--details",
            "--no-color",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "URL: https://example.com/listing/1" in out
    assert "Coordinates: 40.41680, -3.70380" in out
    assert "Calle Mayor 1, Madrid, MD, 28013, ES" in out
    assert "\x1b[" not in out


def test_cli_handles_closed_stdout_pipe(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    class BrokenStdout:
        encoding = "utf-8"

        def isatty(self) -> bool:
            return False

        def write(self, value: object) -> int:
            raise BrokenPipeError

        def flush(self) -> None:
            pass

    fake_providers(monkeypatch, [sample_listing()])
    monkeypatch.setattr(cli.sys, "stdout", BrokenStdout())
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--country",
            "ES",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    assert code == 0
    assert cli.main([], env={}) == 0


def test_cli_missing_credentials_are_actionable(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(
        [
            "search",
            "--location",
            "Toronto",
            "--destination",
            "Union Station",
            "--cache-dir",
            str(tmp_path),
            "--quiet",
        ],
        env={},
    )
    err = capsys.readouterr().err
    assert code == 1
    assert "REALTYAPI_KEY" in err
    assert "rt_secret_value" not in err


def test_cli_rejects_non_finite_numbers_and_orders_query_errors_first(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = [
        "search",
        "--location",
        "Toronto",
        "--destination",
        "Union",
        "--cache-dir",
        str(tmp_path),
        "--quiet",
    ]
    code = cli.main([*base, "--max-rent", "Infinity", "--currency", "CAD"], env={})
    assert code == 2
    assert "finite" in capsys.readouterr().err

    code = cli.main([*base, "--weight", "abc"], env={})
    assert code == 2
    assert "weight" in capsys.readouterr().err

    code = cli.main([*base, "--max-rent", "1000"], env={})
    assert code == 2
    err = capsys.readouterr().err
    assert "rent ceiling" in err
    assert "REALTYAPI_KEY" not in err


def test_cli_provider_option_errors_and_provider_hints(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = [
        "search",
        "--location",
        "Toronto",
        "--destination",
        "Union",
        "--source",
        "realtorca",
        "--cache-dir",
        str(tmp_path),
        "--cache-only",
        "--quiet",
    ]
    code = cli.main([*base, "--source-option", "foo=bar"], env={"REALTYAPI_KEY": "x"})
    assert code == 1
    err = capsys.readouterr().err
    assert "unknown source option 'foo'" in err
    assert "api_key" in err

    def broken(*args: object, **kwargs: object) -> object:
        raise ProviderError("HTTP 429 rate limit exceeded")

    monkeypatch.setattr("rentroute.cli.composition.build_provider", broken)
    code = cli.main([*base, "--source", "fake"], env={})
    assert code == 1
    err = capsys.readouterr().err
    assert "HTTP 429 rate limit exceeded" in err
    assert "Use a positive --limit" not in err


def test_cli_cache_clear_reports_failure(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "cache.sqlite3").mkdir()
    code = cli.main(["cache", "clear", "--cache-dir", str(tmp_path)], env={})
    assert code == 1
    assert "error:" in capsys.readouterr().err
    assert (tmp_path / "cache.sqlite3").exists()


def test_cli_json_output_is_ascii_safe(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    fake_providers(
        monkeypatch,
        [sample_listing(address=Address(display="Café Street"))],
    )
    stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    monkeypatch.setattr(cli.sys, "stdout", stream)
    code = cli.main(
        [
            "search",
            "--location",
            "Madrid",
            "--destination",
            "Sol",
            "--source",
            "fake",
            "--cache-dir",
            str(tmp_path),
            "--json",
            "-",
            "--quiet",
        ],
        env={},
    )
    stream.flush()
    assert code == 0
    payload = json.loads(stream.buffer.getvalue().decode("ascii"))
    assert payload["ranked"][0]["listing"]["address"]["display"] == "Café Street"
