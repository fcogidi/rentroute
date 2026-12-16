from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from rentroute.api.errors import ProviderError, ValidationError
from rentroute.api.models import CacheMode, GeoPoint
from rentroute.infra.pacing import EndpointPacer
from rentroute.providers.transitous import TransitousGeocoder, TransitousRouter
from tests.helpers import (
    FakeClock,
    FakeHttp,
    FakePacer,
    FakeSleeper,
    MemoryCache,
    make_context,
)

PLAN = __import__("json").loads(open("tests/fixtures/transitous_plan.json").read())
GEOCODE = __import__("json").loads(open("tests/fixtures/transitous_geocode.json").read())
ORIGIN = GeoPoint("Home", 43.6688539, -79.4300538)
DEST = GeoPoint("Union", 43.6452, -79.3816)


def test_geocoder_parses_caches_success_and_miss() -> None:
    clock = FakeClock()
    cache = MemoryCache(clock)
    context = make_context(http=FakeHttp([GEOCODE, []]), cache=cache, clock=clock)
    geocoder = TransitousGeocoder(context)
    point = geocoder.geocode("Union Station, Toronto")
    assert point is not None
    assert point.name == "Toronto Union Station"
    assert point.lat == pytest.approx(43.644154)
    assert geocoder.geocode("  union   station, toronto ") == point
    assert len(context.http.calls) == 1

    assert geocoder.geocode("Nowhere") is None
    assert geocoder.geocode("nowhere") is None
    assert len(context.http.calls) == 2


def test_geocoder_cache_only_miss_and_bad_response() -> None:
    offline = make_context(http=FakeHttp(), mode=CacheMode.CACHE_ONLY)
    assert TransitousGeocoder(offline).geocode("Missing") is None
    assert offline.http.calls == []

    malformed = make_context(http=FakeHttp([{"not": "a list"}]))
    with pytest.raises(ProviderError, match="malformed"):
        TransitousGeocoder(malformed).geocode("X")


def test_router_parses_live_motis_plan_and_cache() -> None:
    clock = FakeClock(datetime(2026, 12, 15, 12, 0, tzinfo=UTC))
    cache = MemoryCache(clock)
    pacer = FakePacer()
    context = make_context(
        http=FakeHttp([PLAN, PLAN]),
        cache=cache,
        clock=clock,
        pacer=pacer,
    )
    router = TransitousRouter(context)
    depart = datetime(2026, 12, 20, 9, 0, tzinfo=ZoneInfo("America/Toronto"))
    commute = router.plan(ORIGIN, DEST, depart)
    assert commute is not None
    assert commute.duration_seconds == 2520
    assert commute.transfers == 1
    assert any(leg.name == "300 Bloor-Danforth" for leg in commute.legs)
    assert any(leg.name == "320 Yonge" for leg in commute.legs)
    assert commute.summary().startswith("walk + 300 Bloor-Danforth")

    call = context.http.calls[0]
    assert call["url"].endswith("/v6/plan")
    assert call["params"]["time"] == depart.isoformat()
    assert call["params"]["realtimeMode"] == "OFF"
    assert call["params"]["fromPlace"] == "43.668854,-79.430054"
    assert call["min_interval"] == 3.5
    assert pacer.calls and pacer.calls[0][1] == 3.5

    same_instant = depart.astimezone(UTC)
    assert router.plan(ORIGIN, DEST, same_instant) == commute
    assert len(context.http.calls) == 1


def test_router_now_and_no_route_are_not_cached() -> None:
    clock = FakeClock()
    empty = {"itineraries": [], "direct": []}
    context = make_context(
        http=FakeHttp([PLAN, PLAN, empty, empty]),
        cache=MemoryCache(clock),
        clock=clock,
    )
    router = TransitousRouter(context)
    assert router.plan(ORIGIN, DEST) is not None
    assert router.plan(ORIGIN, DEST) is not None
    depart = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
    assert router.plan(ORIGIN, DEST, depart) is None
    assert router.plan(ORIGIN, DEST, depart) is None
    assert len(context.http.calls) == 4


def test_router_direct_walk_fastest_and_malformed_responses() -> None:
    walk = {"itineraries": [], "direct": [{"duration": 600, "legs": []}]}
    context = make_context(http=FakeHttp([walk]))
    commute = TransitousRouter(context).plan(ORIGIN, DEST)
    assert commute is not None and commute.duration_seconds == 600

    for payload in ({"itineraries": "bad"}, {"itineraries": [{"duration": "nope"}]}):
        bad = make_context(http=FakeHttp([payload]))
        with pytest.raises(ProviderError):
            TransitousRouter(bad).plan(ORIGIN, DEST)


def test_router_rejects_naive_and_past_departures_before_http() -> None:
    clock = FakeClock(datetime(2026, 12, 15, 12, 0, tzinfo=UTC))
    context = make_context(http=FakeHttp(), clock=clock)
    router = TransitousRouter(context)
    with pytest.raises(ValidationError, match="timezone-aware"):
        router.plan(ORIGIN, DEST, datetime(2026, 12, 20, 9, 0))
    with pytest.raises(ValidationError, match="past"):
        router.plan(
            ORIGIN,
            DEST,
            datetime(2026, 12, 15, 11, 0, tzinfo=UTC),
        )
    assert context.http.calls == []


def test_router_cache_only_miss_and_shared_pacer() -> None:
    offline = make_context(http=FakeHttp(), mode=CacheMode.CACHE_ONLY)
    assert (
        TransitousRouter(offline).plan(ORIGIN, DEST, datetime(2026, 12, 20, 9, 0, tzinfo=UTC))
        is None
    )
    assert offline.http.calls == []

    clock = FakeClock()
    sleeper = FakeSleeper(clock)
    shared_pacer = EndpointPacer(clock, sleeper)
    one = TransitousRouter(make_context(pacer=shared_pacer, http=FakeHttp([PLAN])))
    two = TransitousRouter(make_context(pacer=shared_pacer, http=FakeHttp([PLAN])))
    depart = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
    one.plan(ORIGIN, DEST, depart)
    two.plan(ORIGIN, DEST, depart)
    assert sleeper.sleeps == [3.5]
