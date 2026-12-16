from __future__ import annotations

import copy
import json
from decimal import Decimal

import pytest

from rentroute.api.errors import ConfigurationError, HttpError, ProviderError
from rentroute.api.models import CacheMode, RentPeriod, SearchQuery
from rentroute.providers.idealista import IdealistaSource
from tests.helpers import FakeClock, FakeHttp, MemoryCache, make_context

FIXTURE = json.loads(open("tests/fixtures/idealista_page.json").read())
EMPTY = json.loads(open("tests/fixtures/idealista_empty.json").read())


def test_maps_live_fixture_and_preserves_bedroom_semantics() -> None:
    context = make_context(http=FakeHttp([FIXTURE]))
    source = IdealistaSource(context, api_key="key")
    listings = source.fetch(SearchQuery(location="Madrid", country="ES", max_pages=1))
    assert len(listings) == 2
    first = listings[0]
    assert first.id == "113306973"
    assert first.source == "idealista"
    assert first.rent.amount == Decimal("1250")
    assert first.rent.currency == "EUR"
    assert first.rent.period is RentPeriod.MONTH
    assert first.bedrooms == 2
    assert first.rooms_total is None
    assert first.bathrooms == Decimal("1")
    assert first.area_sqm == Decimal("50")
    assert first.address.city == "Madrid"
    assert first.address.region == "Madrid"
    assert first.address.country == "ES"
    assert first.lat == pytest.approx(40.4041556)
    assert first.property_type == "flat"
    assert first.extras["operation"] == "rent"
    assert source.metadata.markets == ("ES", "IT", "PT")
    assert context.http.calls[0]["params"]["country"] == "es"


def test_currency_period_and_empty_pagination() -> None:
    raw = copy.deepcopy(FIXTURE)
    raw["searchResults"][0]["currency"] = "EUR/year"
    context = make_context(http=FakeHttp([raw]))
    listing = IdealistaSource(context, api_key="key").fetch(
        SearchQuery(location="Madrid", country="ES", max_pages=1)
    )[0]
    assert listing.rent.period is RentPeriod.YEAR

    empty_context = make_context(http=FakeHttp([EMPTY]))
    assert (
        IdealistaSource(empty_context, api_key="key").fetch(
            SearchQuery(location="Nowhere", country="ES", max_pages=1)
        )
        == []
    )
    assert len(empty_context.http.calls) == 1


def test_cache_only_and_country_validation() -> None:
    clock = FakeClock()
    cache = MemoryCache(clock)
    context = make_context(http=FakeHttp([FIXTURE]), cache=cache, clock=clock)
    source = IdealistaSource(context, api_key="key")
    first = source.fetch(SearchQuery(location="Madrid", country="ES", max_pages=1))
    assert len(first) == 2
    assert source.fetch(SearchQuery(location="Madrid", country="ES", max_pages=1)) == first
    assert len(context.http.calls) == 1

    offline = make_context(http=FakeHttp(), cache=cache, clock=clock, mode=CacheMode.CACHE_ONLY)
    assert (
        IdealistaSource(offline, api_key="key").fetch(
            SearchQuery(location="Madrid", country="ES", max_pages=1)
        )
        == first
    )
    assert offline.http.calls == []

    with pytest.raises(ConfigurationError, match="country"):
        source.fetch(SearchQuery(location="Madrid"))
    with pytest.raises(ConfigurationError, match="location"):
        source.fetch(SearchQuery(country="ES"))
    with pytest.raises(ConfigurationError, match="RealtyAPI key"):
        IdealistaSource(make_context(), api_key="")


def test_malformed_and_rejected_responses() -> None:
    broken = IdealistaSource(make_context(http=FakeHttp([{"searchResults": "bad"}])), api_key="key")
    with pytest.raises(ProviderError, match="malformed"):
        broken.fetch(SearchQuery(location="Madrid", country="ES", max_pages=1))

    rejected = IdealistaSource(
        make_context(http=FakeHttp([HttpError(401, "bad key", "https://example.test")])),
        api_key="key",
    )
    with pytest.raises(ProviderError, match="rejected"):
        rejected.fetch(SearchQuery(location="Madrid", country="ES", max_pages=1))
