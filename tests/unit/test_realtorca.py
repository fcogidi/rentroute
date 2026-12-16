from __future__ import annotations

import copy
import json
from decimal import Decimal

import pytest

from rentroute.api.errors import ConfigurationError, HttpError, ProviderError
from rentroute.api.models import AreaUnit, CacheMode, RentPeriod, SearchQuery
from rentroute.providers.realtorca import RealtorCaSource
from tests.helpers import FakeClock, FakeHttp, MemoryCache, make_context

FIXTURE = json.loads(open("tests/fixtures/realtorca_page.json").read())


def test_maps_live_fixture_to_normalized_fields() -> None:
    context = make_context(http=FakeHttp([FIXTURE]))
    source = RealtorCaSource(context, api_key="test-key")
    listings = source.fetch(SearchQuery(location="Toronto", max_pages=1))
    assert len(listings) == 2
    first = listings[0]
    assert first.id == "30595446"
    assert first.source == "realtorca"
    assert first.url.endswith(
        "5102-125-blue-jays-way-toronto-waterfront-communities-waterfront-communities-c1"
    )
    assert first.rent.amount == Decimal("4550")
    assert first.rent.currency == "CAD"
    assert first.rent.period is RentPeriod.MONTH
    assert first.bedrooms == 3
    assert first.rooms_total is None
    assert first.bathrooms == Decimal("2")
    assert first.area_sqm == Decimal("92.9023")
    assert first.lat == pytest.approx(43.6457169)
    assert first.address.city == "Toronto"
    assert first.address.region == "Ontario"
    assert first.address.postal_code == "M5V0N5"
    assert first.property_type == "Single Family"
    assert first.building_type == "Apartment"
    assert source.metadata.area_unit is AreaUnit.SQFT
    assert context.http.calls[0]["headers"]["x-realtyapi-key"] == "test-key"
    assert context.http.calls[0]["params"]["searchType"] == "For_Rent"


def test_converts_sqft_range_and_ignores_zero_bucket() -> None:
    raw = copy.deepcopy(FIXTURE)
    building = raw["searchResults"][0]["building"]
    building.pop("sizeInterior")
    building["floorAreaMeasurements"] = [{"AreaUnformatted": "600-699 sqft"}]
    context = make_context(http=FakeHttp([raw]))
    listing = RealtorCaSource(context, api_key="key").fetch(
        SearchQuery(location="Toronto", max_pages=1)
    )[0]
    assert listing.area_sqm == Decimal("600") * Decimal("0.09290304")

    building["floorAreaMeasurements"] = [{"AreaUnformatted": "0-499 sqft"}]
    context = make_context(http=FakeHttp([raw]))
    listing = RealtorCaSource(context, api_key="key").fetch(
        SearchQuery(location="Toronto", max_pages=1)
    )[0]
    assert listing.area_sqm is None


def test_pagination_cache_and_cache_only() -> None:
    page_one = copy.deepcopy(FIXTURE)
    page_one["nextPage"] = True
    page_two = copy.deepcopy(FIXTURE)
    page_two["nextPage"] = False
    clock = FakeClock()
    cache = MemoryCache(clock)
    context = make_context(http=FakeHttp([page_one, page_two]), cache=cache, clock=clock)
    source = RealtorCaSource(context, api_key="key")

    listings = source.fetch(SearchQuery(location="Toronto", max_pages=2))
    assert len(listings) == 4
    assert len(context.http.calls) == 2
    assert source.fetch(SearchQuery(location="Toronto", max_pages=2)) == listings
    assert len(context.http.calls) == 2

    offline_context = make_context(
        http=FakeHttp(), cache=cache, clock=clock, mode=CacheMode.CACHE_ONLY
    )
    assert (
        RealtorCaSource(offline_context, api_key="key").fetch(
            SearchQuery(location="Toronto", max_pages=2)
        )
        == listings
    )

    miss_context = make_context(http=FakeHttp(), mode=CacheMode.CACHE_ONLY)
    assert (
        RealtorCaSource(miss_context, api_key="key").fetch(
            SearchQuery(location="Nowhere", max_pages=2)
        )
        == []
    )
    assert miss_context.http.calls == []


def test_cache_expires_after_ttl() -> None:
    clock = FakeClock()
    cache = MemoryCache(clock)
    context = make_context(http=FakeHttp([FIXTURE, FIXTURE]), cache=cache, clock=clock)
    source = RealtorCaSource(context, api_key="key", cache_ttl="1")
    source.fetch(SearchQuery(location="Toronto", max_pages=1))
    clock.advance(2)
    source.fetch(SearchQuery(location="Toronto", max_pages=1))
    assert len(context.http.calls) == 2


def test_configuration_and_response_errors() -> None:
    with pytest.raises(ConfigurationError, match="RealtyAPI key"):
        RealtorCaSource(make_context(), api_key="")
    source = RealtorCaSource(make_context(), api_key="key")
    with pytest.raises(ConfigurationError, match="location"):
        source.fetch(SearchQuery())
    with pytest.raises(ConfigurationError, match="Canadian"):
        source.fetch(SearchQuery(location="Madrid", country="ES"))
    broken = RealtorCaSource(make_context(http=FakeHttp([{"unexpected": True}])), api_key="key")
    with pytest.raises(ProviderError, match="malformed"):
        broken.fetch(SearchQuery(location="Toronto", max_pages=1))
    rejected = RealtorCaSource(
        make_context(http=FakeHttp([HttpError(401, "bad key", "https://example.test")])),
        api_key="key",
    )
    with pytest.raises(ProviderError, match="rejected"):
        rejected.fetch(SearchQuery(location="Toronto", max_pages=1))
