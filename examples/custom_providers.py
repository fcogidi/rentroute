from __future__ import annotations

from decimal import Decimal

from rentroute.api import (
    PROVIDER_API_VERSION,
    Address,
    Commute,
    GeoPoint,
    Listing,
    Money,
    ProviderContext,
    ProviderMetadata,
    RentPeriod,
    SearchQuery,
)


class ExampleSource:
    metadata = ProviderMetadata(
        name="example",
        api_version=PROVIDER_API_VERSION,
        description="One hard-coded listing for the provider example.",
    )

    def __init__(self, context: ProviderContext, **options: object) -> None:
        self.context = context

    def fetch(self, query: SearchQuery) -> list[Listing]:
        return [
            Listing(
                id="example-1",
                source="example",
                url="https://example.invalid/example-1",
                address=Address(display="1 Example Street", city="Exampleville"),
                lat=43.65,
                lon=-79.38,
                rent=Money(Decimal("1800"), "CAD", RentPeriod.MONTH),
                bedrooms=1,
                area_sqm=Decimal("55"),
            )
        ]


class ExampleGeocoder:
    metadata = ProviderMetadata(
        name="example-geocoder",
        api_version=PROVIDER_API_VERSION,
        description="Returns the same point for every query.",
    )

    def __init__(self, context: ProviderContext, **options: object) -> None:
        self.context = context

    def geocode(self, text: str) -> GeoPoint:
        return GeoPoint(text, 43.64, -79.38)


class FixedRouter:
    metadata = ProviderMetadata(
        name="fixed-router",
        api_version=PROVIDER_API_VERSION,
        description="Returns a fixed scheduled commute estimate.",
    )

    def __init__(self, context: ProviderContext, **options: object) -> None:
        self.context = context

    def plan(
        self,
        origin: GeoPoint,
        destination: GeoPoint,
        depart: object = None,
    ) -> Commute:
        return Commute(duration_seconds=15 * 60, transfers=1, legs=())
