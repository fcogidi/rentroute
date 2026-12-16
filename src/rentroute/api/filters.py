from __future__ import annotations

from .models import SQM_PER_SQFT, AreaUnit, Issue, Listing, RentPeriod, SearchQuery


def evaluate_listing(listing: Listing, query: SearchQuery) -> tuple[bool, Issue | None]:
    """Apply local filters and return whether to keep the listing and a rent warning."""
    rent_warning: Issue | None = None
    if query.max_rent is not None:
        money = listing.rent
        monthly = money.monthly_amount
        if money.amount is None or money.currency is None:
            rent_warning = Issue(
                "rent_unverifiable",
                f"listing {listing.id} has an unknown rent and was kept without a rent check",
                listing_id=listing.id,
            )
        elif money.currency != query.rent_currency:
            rent_warning = Issue(
                "rent_incomparable",
                f"listing {listing.id} is priced in {money.currency}; "
                f"cannot compare with {query.rent_currency}",
                listing_id=listing.id,
            )
        elif money.period is RentPeriod.UNKNOWN or monthly is None:
            rent_warning = Issue(
                "rent_unverifiable",
                f"listing {listing.id} has an unknown rent period and was kept "
                "without a rent check",
                listing_id=listing.id,
            )
        elif monthly > query.max_rent:
            return False, None

    if (
        query.min_bedrooms is not None
        and listing.bedrooms is not None
        and listing.bedrooms < query.min_bedrooms
    ):
        return False, None
    if (
        query.min_bathrooms is not None
        and listing.bathrooms is not None
        and listing.bathrooms < query.min_bathrooms
    ):
        return False, None
    if query.min_area is not None and listing.area_sqm is not None:
        minimum = query.min_area
        if query.min_area_unit is AreaUnit.SQFT:
            minimum = minimum * SQM_PER_SQFT
        if listing.area_sqm < minimum:
            return False, None

    if query.property_type:
        labels = [
            label
            for label in (listing.property_type, listing.building_type)
            if label and label.strip()
        ]
        if labels and not any(
            query.property_type.casefold() in label.casefold() for label in labels
        ):
            return False, None

    if query.keywords:
        haystack = f"{listing.description} {listing.address.display}".casefold()
        for keyword in query.keywords:
            if keyword.casefold() not in haystack:
                return False, None

    return True, rent_warning
