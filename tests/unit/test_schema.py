from __future__ import annotations

import json
from decimal import Decimal
from importlib.resources import files

import jsonschema

from rentroute import (
    Address,
    Aggregation,
    Destination,
    DestinationCommute,
    Issue,
    Listing,
    Money,
    PlanResult,
    RankedListing,
    RentPeriod,
    SearchQuery,
    SearchResult,
)
from rentroute.api.models import SCHEMA_VERSION, Commute, GeoPoint


def schema() -> dict:
    return json.loads(files("rentroute.schemas").joinpath("result-v1.json").read_text())


def test_published_schema_matches_package_resource() -> None:
    assert json.loads(open("docs/schema/result-v1.json").read()) == schema()
    assert json.loads(open("docs/schema/providers-v1.json").read()) == json.loads(
        files("rentroute.schemas").joinpath("providers-v1.json").read_text()
    )


def test_search_and_plan_results_validate() -> None:
    query = SearchQuery(
        location="Madrid",
        country="ES",
        destinations=(Destination("Sol", weight=Decimal("2")),),
        max_rent=Decimal("2000"),
        rent_currency="EUR",
        aggregation=Aggregation.WEIGHTED_MEAN,
    )
    listing = Listing(
        id="1",
        source="idealista",
        address=Address(display="Calle Mayor", country="ES"),
        rent=Money(Decimal("1250"), "EUR", RentPeriod.MONTH),
        bedrooms=2,
        rooms_total=Decimal("3.5"),
        bathrooms=Decimal("1"),
        area_sqm=Decimal("50"),
    )
    search = SearchResult(
        query=query,
        destinations=(),
        ranked=(
            RankedListing(
                listing,
                (DestinationCommute(0, Commute(900, 1, ())),),
                Decimal("900"),
            ),
        ),
        counts={"fetched": 1, "final": 1},
        errors=(Issue("example", "example issue", listing_id="1"),),
        warnings=(Issue("rent_incomparable", "example warning", listing_id="1"),),
        attributions=("example",),
    ).to_dict()
    jsonschema.validate(search, schema())

    plan = PlanResult(
        origin=GeoPoint("Home", 43.65, -79.38),
        destination=GeoPoint("Work", 43.64, -79.38),
        commute=Commute(900, 0, ()),
        errors=(),
        attributions=("example",),
    ).to_dict()
    assert plan["schema_version"] == SCHEMA_VERSION
    jsonschema.validate(plan, schema())
