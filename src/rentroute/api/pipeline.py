from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from .cancellation import CancelToken
from .context import ProviderMetadata
from .errors import ConfigurationError, RentRouteError, RouteBudgetError, ValidationError
from .filters import evaluate_listing
from .models import (
    Aggregation,
    DestinationCommute,
    GeoPoint,
    Issue,
    Listing,
    RankedListing,
    ResolvedDestination,
    SearchQuery,
    SearchResult,
    SearchStatus,
)
from .progress import NullProgress, Progress, ProgressEvent
from .protocols import Clock, Geocoder, ListingSource, Router
from .schedule import resolve_departure
from .validation import validate_query, validate_route_budget


class Hunter:
    """Synchronous search pipeline with injected providers."""

    def __init__(
        self,
        source: ListingSource,
        geocoder: Geocoder,
        router: Router,
        *,
        progress: Progress | None = None,
        cancel: CancelToken | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.source = source
        self.geocoder = geocoder
        self.router = router
        self.progress = progress or NullProgress()
        self.cancel = cancel or CancelToken()
        self.clock = clock
        self._attributions = tuple(
            dict.fromkeys(
                metadata.attribution
                for provider in (source, geocoder, router)
                for metadata in (_provider_metadata(provider),)
                if metadata is not None and metadata.attribution
            )
        )

    def run(self, query: SearchQuery) -> SearchResult:
        """Run one search and return ranked results and structured issues."""
        try:
            validate_query(query)
            depart = resolve_departure(
                query.depart,
                query.date,
                query.timezone,
                now=self.clock.now() if self.clock else datetime.now(UTC),
            )
        except ValidationError as exc:
            code = "route_budget" if isinstance(exc, RouteBudgetError) else "validation_error"
            return self._finish(self._failed(query, code, str(exc)))

        self._emit("search_started", "search started")
        if self.cancel.is_cancelled:
            return self._finish(self._cancelled(query, {}))

        self._emit("fetch_started", "fetching listings", location=query.location)
        counts: dict[str, int] = {}
        try:
            fetched = list(self.source.fetch(query))
        except RentRouteError as exc:
            code = (
                "configuration_error"
                if isinstance(exc, ConfigurationError)
                else "validation_error"
                if isinstance(exc, ValidationError)
                else "source_error"
            )
            return self._finish(self._failed(query, code, str(exc), counts=counts))
        counts["fetched"] = len(fetched)
        self._emit("fetch_completed", "listings fetched", count=len(fetched))
        if self.cancel.is_cancelled:
            return self._finish(self._cancelled(query, counts))

        kept: list[tuple[Listing, Issue | None]] = []
        for listing in fetched:
            keep, warning = evaluate_listing(listing, query)
            if keep:
                kept.append((listing, warning))
        counts["after_filters"] = len(kept)
        self._emit("filter_completed", "filters applied", count=len(kept))

        selected = kept[: query.limit]
        counts["selected"] = len(selected)
        try:
            validate_route_budget(query, len(selected))
        except RouteBudgetError as exc:
            return self._finish(
                self._failed(
                    query,
                    "route_budget",
                    str(exc),
                    counts=counts,
                    warnings=self._warnings(selected),
                )
            )
        warnings = self._warnings(selected)

        resolved: list[ResolvedDestination] = []
        for index, input_destination in enumerate(query.destinations):
            if self.cancel.is_cancelled:
                return self._finish(self._cancelled(query, counts, destinations=resolved))
            try:
                point = self.geocoder.geocode(input_destination.query)
            except RentRouteError as exc:
                return self._finish(
                    self._failed(
                        query,
                        "destination_error",
                        str(exc),
                        counts=counts,
                        destinations=tuple(resolved),
                        warnings=warnings,
                        destination_index=index,
                    )
                )
            if point is None:
                issue = Issue(
                    "destination_not_found",
                    f"could not geocode destination {input_destination.query!r}",
                    destination_index=index,
                )
                return self._finish(
                    self._failed(
                        query,
                        issue.code,
                        issue.message,
                        counts=counts,
                        destinations=tuple(resolved),
                        warnings=warnings,
                        destination_index=index,
                    )
                )
            resolved.append(
                ResolvedDestination(
                    query=input_destination.query,
                    label=input_destination.label,
                    weight=input_destination.weight,
                    point=point,
                )
            )
            self._emit(
                "destination_resolved",
                f"resolved {input_destination.query}",
                destination_index=index,
                name=point.name,
                lat=point.lat,
                lon=point.lon,
            )

        if self.cancel.is_cancelled:
            return self._finish(self._cancelled(query, counts, destinations=tuple(resolved)))

        planned = len(selected) * len(resolved)
        self._emit(
            "routing_started",
            f"routing {len(selected)} listing(s) to {len(resolved)} destination(s)",
            selected=len(selected),
            destinations=len(resolved),
            route_call_budget=query.route_call_cap,
            planned_calls=planned,
        )

        ranked: list[RankedListing] = []
        errors: list[Issue] = []
        route_calls = 0
        cancelled = False

        for index, (listing, _) in enumerate(selected, start=1):
            if self.cancel.is_cancelled:
                cancelled = True
                break
            origin: GeoPoint | None = None
            if listing.lat is not None and listing.lon is not None:
                origin = GeoPoint(
                    name=listing.address.display or listing.id,
                    lat=listing.lat,
                    lon=listing.lon,
                )
            else:
                address = listing.address.display.strip()
                if not address:
                    errors.append(
                        Issue(
                            "origin_unavailable",
                            f"listing {listing.id} has neither coordinates nor an address",
                            listing_id=listing.id,
                        )
                    )
                    ranked.append(
                        RankedListing(
                            listing=listing,
                            commutes=tuple(
                                DestinationCommute(destination_index=i)
                                for i in range(len(resolved))
                            ),
                        )
                    )
                    continue
                try:
                    origin = self.geocoder.geocode(address)
                except RentRouteError as exc:
                    errors.append(
                        Issue(
                            "origin_geocode_failed",
                            f"could not geocode listing {listing.id}: {exc}",
                            listing_id=listing.id,
                        )
                    )
                    ranked.append(
                        RankedListing(
                            listing=listing,
                            commutes=tuple(
                                DestinationCommute(destination_index=i)
                                for i in range(len(resolved))
                            ),
                        )
                    )
                    continue
                if origin is None:
                    errors.append(
                        Issue(
                            "origin_not_found",
                            f"could not geocode listing address {address!r}",
                            listing_id=listing.id,
                        )
                    )
                    ranked.append(
                        RankedListing(
                            listing=listing,
                            commutes=tuple(
                                DestinationCommute(destination_index=i)
                                for i in range(len(resolved))
                            ),
                        )
                    )
                    continue
                origin = GeoPoint(name=address, lat=origin.lat, lon=origin.lon)
                if self.cancel.is_cancelled:
                    cancelled = True
                    break

            commutes: list[DestinationCommute] = []
            for destination_index, resolved_destination in enumerate(resolved):
                if self.cancel.is_cancelled:
                    cancelled = True
                    break
                commute = None
                failed = False
                try:
                    route_calls += 1
                    commute = self.router.plan(origin, resolved_destination.point, depart)
                except RentRouteError as exc:
                    failed = True
                    errors.append(
                        Issue(
                            "route_failed",
                            f"route failed for listing {listing.id}: {exc}",
                            listing_id=listing.id,
                            destination_index=destination_index,
                        )
                    )
                if commute is None and not failed:
                    errors.append(
                        Issue(
                            "no_route",
                            f"no route found for listing {listing.id} to "
                            f"{resolved_destination.display_name}",
                            listing_id=listing.id,
                            destination_index=destination_index,
                        )
                    )
                commutes.append(DestinationCommute(destination_index, commute))
                if self.cancel.is_cancelled:
                    cancelled = True
                    break

            if cancelled and len(commutes) != len(resolved):
                break
            completed = tuple(commutes)
            score = self._score(completed, resolved, query.aggregation)
            ranked.append(
                RankedListing(
                    listing=listing,
                    commutes=completed,
                    score_seconds=score,
                )
            )
            counts["routed"] = counts.get("routed", 0) + 1
            self._emit(
                "listing_routed",
                f"routed listing {index} of {len(selected)}",
                index=index,
                total=len(selected),
                listing_id=listing.id,
                duration_seconds=(float(score) if score is not None else None),
            )
            if cancelled:
                break

        counts["route_calls"] = route_calls
        counts["route_call_budget"] = query.route_call_cap
        self._emit(
            "routing_completed",
            "routing completed",
            routed=counts.get("routed", 0),
            route_calls=route_calls,
            cancelled=cancelled,
        )

        if query.max_commute_minutes is not None:
            ceiling = query.max_commute_minutes * Decimal(60)
            ranked = [
                item
                for item in ranked
                if all(
                    destination_commute.commute is not None
                    and Decimal(destination_commute.commute.duration_seconds) <= ceiling
                    for destination_commute in item.commutes
                )
            ]

        ranked.sort(
            key=lambda item: (
                item.score_seconds is None,
                item.score_seconds if item.score_seconds is not None else Decimal(0),
            )
        )
        counts["final"] = len(ranked)
        status = SearchStatus.CANCELLED if cancelled else SearchStatus.OK
        result = SearchResult(
            query=query,
            status=status,
            destinations=tuple(resolved),
            ranked=tuple(ranked),
            counts=counts,
            errors=tuple(errors),
            warnings=tuple(warnings),
            attributions=self._attributions,
        )
        self._emit(
            "search_completed",
            f"search completed with status {status.value}",
            status=status.value,
            counts=counts,
        )
        return result

    @staticmethod
    def _score(
        commutes: tuple[DestinationCommute, ...],
        destinations: list[ResolvedDestination],
        aggregation: Aggregation,
    ) -> Decimal | None:
        durations = [
            item.commute.duration_seconds if item.commute is not None else None for item in commutes
        ]
        if len(durations) != len(destinations) or any(value is None for value in durations):
            return None
        values = [Decimal(value) for value in durations if value is not None]
        if aggregation is Aggregation.WORST:
            return max(values)
        total_weight = sum((destination.weight for destination in destinations), Decimal(0))
        weighted = sum(
            (
                value * destination.weight
                for value, destination in zip(values, destinations, strict=True)
            ),
            Decimal(0),
        )
        return weighted / total_weight

    @staticmethod
    def _warnings(selected: list[tuple[Listing, Issue | None]]) -> list[Issue]:
        return [warning for _, warning in selected if warning is not None]

    def _failed(
        self,
        query: SearchQuery,
        code: str,
        message: str,
        *,
        counts: dict[str, int] | None = None,
        warnings: list[Issue] | None = None,
        destinations: tuple[ResolvedDestination, ...] = (),
        destination_index: int | None = None,
    ) -> SearchResult:
        return SearchResult(
            query=query,
            status=SearchStatus.ERROR,
            destinations=destinations,
            counts=counts or {},
            errors=(
                Issue(
                    code,
                    message,
                    destination_index=destination_index,
                ),
            ),
            warnings=tuple(warnings or ()),
            attributions=self._attributions,
        )

    def _cancelled(
        self,
        query: SearchQuery,
        counts: dict[str, int],
        *,
        destinations: tuple[ResolvedDestination, ...] = (),
    ) -> SearchResult:
        return SearchResult(
            query=query,
            status=SearchStatus.CANCELLED,
            destinations=destinations,
            counts=counts,
            attributions=self._attributions,
        )

    def _finish(self, result: SearchResult) -> SearchResult:
        self._emit(
            "search_completed",
            f"search completed with status {result.status.value}",
            status=result.status.value,
            counts=result.counts,
        )
        return result

    def _emit(self, kind: str, message: str = "", **data: object) -> None:
        try:
            self.progress.emit(ProgressEvent(kind=kind, message=message, data=data))
        except Exception:
            pass


def _provider_metadata(provider: object) -> ProviderMetadata | None:
    metadata = getattr(provider, "metadata", None)
    return metadata if isinstance(metadata, ProviderMetadata) else None
