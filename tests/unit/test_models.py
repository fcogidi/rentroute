from __future__ import annotations

import json
from decimal import Decimal

import pytest

from rentroute import (
    Address,
    Commute,
    Destination,
    Leg,
    Listing,
    Money,
    RentPeriod,
    SearchQuery,
    SearchResult,
)


def test_money_period_conversion() -> None:
    weekly = Money(Decimal("600"), "cad", RentPeriod.WEEK)
    assert weekly.currency == "CAD"
    assert weekly.monthly_amount == Decimal("600") * Decimal(52) / Decimal(12)
    assert Money(Decimal("2400"), "CAD", RentPeriod.MONTH).monthly_amount == Decimal("2400")
    assert Money(Decimal("24000"), "CAD", RentPeriod.YEAR).monthly_amount == Decimal("2000")
    assert Money.unknown().monthly_amount is None
    assert Money(Decimal("1000"), "CAD", RentPeriod.UNKNOWN).monthly_amount is None


def test_listing_roundtrip_preserves_unknowns_and_serializes_deterministically() -> None:
    listing = Listing(
        id="a1",
        source="example",
        address=Address(display="1 Test St", country="CA", city="Toronto"),
        lat=43.65,
        lon=-79.38,
        rent=Money.unknown(),
        bedrooms=None,
        rooms_total=Decimal("3.5"),
        area_sqm=Decimal("60.4"),
        extras={"portal": "example"},
    )
    restored = Listing.from_dict(json.loads(json.dumps(listing.to_dict())))
    assert restored.bedrooms is None
    assert restored.rooms_total == Decimal("3.5")
    assert restored.rent == Money.unknown()
    assert restored.address.city == "Toronto"
    assert restored.extras == {"portal": "example"}


def test_result_serialization_is_stable() -> None:
    query = SearchQuery(
        location="Toronto",
        destinations=(Destination("Union Station", weight=Decimal("2")),),
        max_rent=Decimal("2500"),
        rent_currency="CAD",
    )
    result = SearchResult(
        query=query,
        counts={"fetched": 1, "final": 1},
        ranked=(),
    )
    first = json.dumps(result.to_dict(), sort_keys=True)
    second = json.dumps(result.to_dict(), sort_keys=True)
    assert first == second
    assert result.to_dict()["schema_version"] == 1
    assert result.to_dict()["query"]["destinations"][0]["weight"] == 2.0
    assert Commute(600, 1, (Leg("WALK", "", 120),)).summary() == "walk"


def test_non_finite_query_numbers_are_rejected() -> None:
    with pytest.raises(ValueError, match="finite"):
        SearchQuery(max_rent=Decimal("Infinity"), rent_currency="CAD")
    with pytest.raises(ValueError, match="finite"):
        Money(Decimal("NaN"), "CAD", RentPeriod.MONTH)
