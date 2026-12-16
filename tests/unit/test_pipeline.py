from __future__ import annotations

from decimal import Decimal

from rentroute import (
    Aggregation,
    CancelToken,
    Commute,
    ConfigurationError,
    Destination,
    GeoPoint,
    Listing,
    Money,
    ProviderError,
    RentPeriod,
    SearchQuery,
    SearchStatus,
    ValidationError,
)
from rentroute.api.pipeline import Hunter
from tests.helpers import FakeClock, RecordingProgress, commute


class FakeSource:
    def __init__(self, listings: list[Listing]) -> None:
        self.listings = listings
        self.calls = 0

    def fetch(self, query: SearchQuery) -> list[Listing]:
        self.calls += 1
        return list(self.listings)


class FakeGeocoder:
    def __init__(self, raise_for: set[str] | None = None, missing: set[str] | None = None) -> None:
        self.calls = 0
        self.raise_for = raise_for or set()
        self.missing = missing or set()

    def geocode(self, text: str) -> GeoPoint | None:
        self.calls += 1
        if text in self.raise_for:
            raise ProviderError("geocoder down")
        if text in self.missing:
            return None
        return GeoPoint(text, 43.65, -79.38)


class FakeRouter:
    def __init__(self, durations: dict[str, list[int | None | Exception]] | None = None) -> None:
        self.calls: list[str] = []
        self.durations = durations or {}

    def plan(
        self, origin: GeoPoint, destination: GeoPoint, depart: object = None
    ) -> Commute | None:
        self.calls.append(f"{origin.name}->{destination.name}")
        values = self.durations.get(origin.name, [20])
        index = sum(1 for call in self.calls if call.startswith(origin.name + "->")) - 1
        value = values[min(index, len(values) - 1)]
        if isinstance(value, Exception):
            raise value
        return commute(value) if value is not None else None


def listing(identifier: str, **kwargs: object) -> Listing:
    base = dict(
        id=identifier, source="fake", address=__import__("rentroute").Address(display=identifier)
    )
    base.update(kwargs)
    return Listing(**base)  # type: ignore[arg-type]


def test_multi_destination_weighted_mean_and_deterministic_ties() -> None:
    listings = [
        listing("A", lat=43.7, lon=-79.4),
        listing("B", lat=43.66, lon=-79.4),
        listing("C", lat=43.66, lon=-79.4),
        listing("D", lat=43.68, lon=-79.4),
    ]
    router = FakeRouter(
        {
            "A": [15, 30],
            "B": [15, 15],
            "C": [15, 15],
            "D": [20, 20],
        }
    )
    query = SearchQuery(
        destinations=(
            Destination("One", weight=Decimal("3")),
            Destination("Two", weight=Decimal("1")),
        ),
        limit=10,
        aggregation=Aggregation.WEIGHTED_MEAN,
    )
    result = Hunter(FakeSource(listings), FakeGeocoder(), router).run(query)
    assert result.status is SearchStatus.OK
    assert [item.listing.id for item in result.ranked] == ["B", "C", "A", "D"]
    by_id = {item.listing.id: item for item in result.ranked}
    assert by_id["A"].score_seconds == Decimal("1125")
    assert len(by_id["A"].commutes) == 2
    assert by_id["A"].commutes[1].commute is not None
    assert by_id["A"].commutes[1].commute.duration_seconds == 1800

    worst = SearchQuery(
        destinations=query.destinations,
        limit=10,
        aggregation=Aggregation.WORST,
    )
    worst_result = Hunter(
        FakeSource(listings),
        FakeGeocoder(),
        FakeRouter({key: [15, 30] if key == "A" else [15, 15] for key in "ABCD"}),
    ).run(worst)
    assert worst_result.ranked[0].score_seconds == Decimal("900")
    assert worst_result.ranked[-1].score_seconds == Decimal("1800")


def test_filters_keep_unknown_values_and_warn_for_rent_checks() -> None:
    listings = [
        listing(
            "known", lat=43.65, lon=-79.38, rent=Money(Decimal("900"), "CAD", RentPeriod.MONTH)
        ),
        listing(
            "weekly", lat=43.65, lon=-79.38, rent=Money(Decimal("300"), "CAD", RentPeriod.WEEK)
        ),
        listing("euro", lat=43.65, lon=-79.38, rent=Money(Decimal("800"), "EUR", RentPeriod.MONTH)),
        listing("unknown", lat=43.65, lon=-79.38),
        listing(
            "rooms-only",
            lat=43.65,
            lon=-79.38,
            rent=Money(Decimal("900"), "CAD", RentPeriod.MONTH),
            rooms_total=Decimal("3.5"),
        ),
        listing(
            "wrong-type",
            lat=43.65,
            lon=-79.38,
            rent=Money(Decimal("900"), "CAD", RentPeriod.MONTH),
            property_type="House",
        ),
    ]
    query = SearchQuery(
        destinations=(Destination("Union"),),
        max_rent=Decimal("1000"),
        rent_currency="CAD",
        min_bedrooms=2,
        min_area=Decimal("50"),
        min_area_unit=__import__("rentroute").AreaUnit.SQM,
        property_type="Apartment",
        limit=10,
    )
    result = Hunter(FakeSource(listings), FakeGeocoder(), FakeRouter()).run(query)
    ids = [item.listing.id for item in result.ranked]
    assert ids == ["known", "euro", "unknown", "rooms-only"]
    assert "weekly" not in ids
    assert "wrong-type" not in ids
    assert {warning.code for warning in result.warnings} == {
        "rent_incomparable",
        "rent_unverifiable",
    }
    assert {warning.listing_id for warning in result.warnings} == {"euro", "unknown"}


def test_max_commute_excludes_partial_or_over_limit_scores() -> None:
    listings = [
        listing("good", lat=43.65),
        listing("slow", lat=43.66),
        listing("missing", lat=43.67),
    ]
    router = FakeRouter({"good": [20], "slow": [45], "missing": [None]})
    query = SearchQuery(
        destinations=(Destination("Union"),),
        limit=10,
        max_commute_minutes=Decimal("30"),
    )
    result = Hunter(FakeSource(listings), FakeGeocoder(), router).run(query)
    assert [item.listing.id for item in result.ranked] == ["good"]


def test_budget_fails_before_geocoding_or_routing() -> None:
    listings = [listing(f"L{i}", lat=43.65) for i in range(10)]
    geocoder = FakeGeocoder()
    router = FakeRouter()
    query = SearchQuery(
        destinations=(Destination("One"), Destination("Two")),
        limit=5,
        route_call_cap=9,
    )
    result = Hunter(FakeSource(listings), geocoder, router).run(query)
    assert result.status is SearchStatus.ERROR
    assert result.errors[0].code == "route_budget"
    assert "reduce" in result.errors[0].message.lower()
    assert geocoder.calls == 0
    assert router.calls == []


def test_invalid_query_and_destination_failure_are_structured() -> None:
    source = FakeSource([listing("A", lat=43.65)])
    router = FakeRouter()
    invalid = Hunter(source, FakeGeocoder(), router).run(SearchQuery())
    assert invalid.status is SearchStatus.ERROR
    assert invalid.errors[0].code == "validation_error"
    assert source.calls == 0

    missing = Hunter(
        FakeSource([listing("A", lat=43.65)]),
        FakeGeocoder(missing={"Nowhere"}),
        router,
    ).run(SearchQuery(destinations=(Destination("Nowhere"),)))
    assert missing.status is SearchStatus.ERROR
    assert missing.errors[0].code == "destination_not_found"
    assert router.calls == []


def test_listing_failures_are_isolated_and_reported() -> None:
    listings = [listing("bad-origin"), listing("partial", lat=43.66)]
    geocoder = FakeGeocoder(raise_for={"bad-origin"})
    router = FakeRouter({"partial": [15, ProviderError("route down")]})
    query = SearchQuery(
        destinations=(Destination("One"), Destination("Two")),
        limit=10,
    )
    result = Hunter(FakeSource(listings), geocoder, router).run(query)
    assert result.status is SearchStatus.OK
    by_id = {item.listing.id: item for item in result.ranked}
    assert by_id["bad-origin"].score_seconds is None
    assert by_id["partial"].score_seconds is None
    assert by_id["partial"].commutes[0].commute is not None
    assert by_id["partial"].commutes[1].commute is None
    assert any(
        issue.code == "origin_geocode_failed" and issue.listing_id == "bad-origin"
        for issue in result.errors
    )
    assert any(
        issue.code == "route_failed" and issue.destination_index == 1 for issue in result.errors
    )


def test_cancellation_preserves_completed_results_and_progress_events() -> None:
    token = CancelToken()
    listings = [listing("first", lat=43.65), listing("second", lat=43.66)]

    class CancellingRouter(FakeRouter):
        def plan(self, origin: GeoPoint, destination: GeoPoint, depart: object = None) -> Commute:
            self.calls.append(f"{origin.name}->{destination.name}")
            token.cancel()
            return commute(20)

    progress = RecordingProgress()
    router = CancellingRouter()
    result = Hunter(
        FakeSource(listings),
        FakeGeocoder(),
        router,
        progress=progress,
        cancel=token,
        clock=FakeClock(),
    ).run(SearchQuery(destinations=(Destination("Union"),), limit=10))
    assert result.status is SearchStatus.CANCELLED
    assert [item.listing.id for item in result.ranked] == ["first"]
    assert router.calls == ["first->Union"]
    kinds = [event.kind for event in progress.events]
    for expected in (
        "fetch_started",
        "fetch_completed",
        "filter_completed",
        "destination_resolved",
        "routing_started",
        "listing_routed",
        "routing_completed",
        "search_completed",
    ):
        assert expected in kinds


def test_source_failure_and_no_route_are_distinct() -> None:
    class BrokenSource:
        def fetch(self, query: SearchQuery) -> list[Listing]:
            raise ProviderError("no key")

    failed = Hunter(BrokenSource(), FakeGeocoder(), FakeRouter()).run(
        SearchQuery(destinations=(Destination("Union"),))
    )
    assert failed.status is SearchStatus.ERROR
    assert failed.errors[0].code == "source_error"

    no_route = Hunter(
        FakeSource([listing("A", lat=43.65)]),
        FakeGeocoder(),
        FakeRouter({"A": [None]}),
    ).run(SearchQuery(destinations=(Destination("Union"),)))
    assert no_route.status is SearchStatus.OK
    assert no_route.ranked[0].score_seconds is None
    assert no_route.errors[0].code == "no_route"


def test_source_configuration_and_router_validation_errors_are_structured() -> None:
    class ConfigurationSource(FakeSource):
        def fetch(self, query: SearchQuery) -> list[Listing]:
            raise ConfigurationError("unsupported market")

    failed = Hunter(ConfigurationSource([]), FakeGeocoder(), FakeRouter()).run(
        SearchQuery(destinations=(Destination("Union"),))
    )
    assert failed.status is SearchStatus.ERROR
    assert failed.errors[0].code == "configuration_error"

    router = FakeRouter({"B": [ValidationError("past departure")]})
    partial = Hunter(
        FakeSource([listing("A", lat=43.65), listing("B", lat=43.66)]),
        FakeGeocoder(),
        router,
    ).run(SearchQuery(destinations=(Destination("Union"),), limit=10))
    assert partial.status is SearchStatus.OK
    assert partial.ranked[0].listing.id == "A"
    assert partial.ranked[1].score_seconds is None
    assert partial.errors[0].code == "route_failed"
    assert partial.errors[0].listing_id == "B"
