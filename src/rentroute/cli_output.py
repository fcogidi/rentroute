from __future__ import annotations

import base64
import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import TextIO

from . import terminal as term
from .api.models import (
    SQM_PER_SQFT,
    AreaUnit,
    Commute,
    Listing,
    Money,
    RankedListing,
    RentPeriod,
    SearchResult,
    SearchStatus,
)
from .api.progress import ProgressEvent
from .terminal import TerminalCapability, plain_terminal

_PERIOD_SUFFIX = {
    RentPeriod.WEEK: "/wk",
    RentPeriod.MONTH: "/mo",
    RentPeriod.YEAR: "/yr",
    RentPeriod.UNKNOWN: "/?",
}
_PERIOD_LABEL = {
    RentPeriod.WEEK: "wk",
    RentPeriod.MONTH: "mo",
    RentPeriod.YEAR: "yr",
    RentPeriod.UNKNOWN: "",
}


def format_rent(money: Money) -> str:
    if money.amount is None:
        return "?"
    currency = term.sanitize_text(money.currency or "?")
    return f"{currency} {_amount_text(money.amount)}{_PERIOD_SUFFIX[money.period]}"


def format_area(
    area_sqm: Decimal | None, unit: AreaUnit, *, terminal: TerminalCapability | None = None
) -> str:
    if area_sqm is None:
        return "?"
    label = (
        "sqft"
        if unit is AreaUnit.SQFT
        else ("m²" if (terminal is None or terminal.unicode) else "sqm")
    )
    return f"{_area_number(area_sqm, unit)} {label}"


def format_table(
    result: SearchResult,
    area_unit: AreaUnit,
    *,
    terminal: TerminalCapability | None = None,
    details: bool = False,
) -> str:
    terminal = terminal or plain_terminal()
    if not result.ranked:
        return "No listings matched." if result.status is SearchStatus.OK else "Search cancelled."
    if details or _use_stacked(result, area_unit, terminal):
        body = _format_stacked(result, area_unit, terminal, details=details)
    else:
        body = _format_wide_table(result, area_unit, terminal)
    legend = _route_legend(result, terminal)
    if legend:
        body += "\n" + "\n".join(term.wrap_display(legend, terminal.width))
    return body


def format_destinations(
    result: SearchResult,
    *,
    terminal: TerminalCapability | None = None,
    details: bool = False,
) -> str:
    terminal = terminal or plain_terminal()
    parts: list[str] = []
    for index, destination in enumerate(result.destinations, start=1):
        label = term.sanitize_text(destination.display_name)
        detail = f"weight {_plain_decimal(destination.weight)}"
        if details:
            detail += f"; {destination.point.lat:.5f}, {destination.point.lon:.5f}"
        parts.append(f"{index} = {label} ({detail})")
    if not parts:
        return ""
    width = terminal.width
    if width is None:
        return terminal.delimiter.join(parts)
    return "\n".join(term.wrap_display(terminal.delimiter.join(parts), width))


def format_summary(result: SearchResult, *, terminal: TerminalCapability | None = None) -> str:
    terminal = terminal or plain_terminal()
    counts = result.counts
    fetched = counts.get("fetched", 0)
    parts = [f"{fetched} fetched"]
    selected = counts.get("selected", 0)
    routed = counts.get("routed", 0)
    if selected == routed:
        parts.append(f"{selected} selected/routed")
    else:
        parts.append(f"{selected} selected")
        parts.append(f"{routed} routed")
    final = counts.get("final")
    if final is not None and final != routed:
        parts.append(f"{final} final")
    route_calls = counts.get("route_calls", 0)
    route_budget = counts.get("route_call_budget", result.query.route_call_cap)
    parts.append(f"{route_calls}/{route_budget} route calls")
    return terminal.delimiter.join(parts)


def format_attributions(result: SearchResult, *, terminal: TerminalCapability | None = None) -> str:
    terminal = terminal or plain_terminal()
    lines = []
    for attribution in result.attributions:
        text = term.sanitize_text(attribution)
        if text:
            lines.append(f"{terminal.style('Sources:', 'dim')} {text}")
    return "\n".join(lines)


def render_report(
    result: SearchResult,
    area_unit: AreaUnit,
    *,
    terminal: TerminalCapability | None = None,
    details: bool = False,
    source: str = "",
) -> str:
    terminal = terminal or plain_terminal()
    sections: list[str] = []
    location = term.sanitize_text(result.query.location)
    source_name = term.sanitize_text(source)
    header_parts = ["rentroute"]
    if location:
        header_parts.append(location)
    if source_name:
        header_parts.append(source_name)
    header_lines = term.wrap_display(terminal.delimiter.join(header_parts), terminal.width)
    if header_lines:
        first = header_lines[0]
        if first.startswith("rentroute"):
            first = terminal.style("rentroute", "bold") + first[len("rentroute") :]
        header_lines[0] = first
    sections.append("\n".join(header_lines))
    destinations = format_destinations(result, terminal=terminal, details=details)
    if destinations:
        sections.append(destinations)
    departure_label = _departure_label(result, terminal)
    departure_lines = term.wrap_display(f"Departure {departure_label}", terminal.width)
    if departure_lines and departure_lines[0].startswith("Departure"):
        departure_lines[0] = (
            terminal.style("Departure", "dim") + departure_lines[0][len("Departure") :]
        )
    sections.append("\n".join(departure_lines))
    sections.append("")
    sections.append(format_table(result, area_unit, terminal=terminal, details=details))
    sections.append("")
    summary_lines = term.wrap_display(format_summary(result, terminal=terminal), terminal.width)
    sections.append("\n".join(summary_lines))
    attributions = format_attributions(result, terminal=terminal)
    if attributions:
        attributed_lines: list[str] = []
        for attribution in result.attributions:
            text = term.sanitize_text(attribution)
            if not text:
                continue
            wrapped = term.wrap_display(f"Sources: {text}", terminal.width)
            if wrapped:
                wrapped[0] = terminal.style("Sources:", "dim") + wrapped[0][len("Sources:") :]
            attributed_lines.extend(wrapped)
        if attributed_lines:
            sections.append("\n".join(attributed_lines))
    return "\n".join(sections)


def json_text(result: SearchResult) -> str:
    return json.dumps(result.to_dict(), indent=2, ensure_ascii=True, allow_nan=False)


def write_json(result: SearchResult, target: str) -> None:
    text = json_text(result)
    if target == "-":
        print(text)
    else:
        Path(target).write_text(text + "\n", encoding="utf-8")


class ConsoleProgress:
    """Single-line stderr progress and Rex OSC 7501 status reports."""

    def __init__(
        self,
        stream: TextIO | None = None,
        *,
        terminal: TerminalCapability | None = None,
        enabled: bool = True,
        rex_enabled: bool = True,
    ) -> None:
        self._stream = stream or sys.stderr
        self.terminal = terminal or term.detect_terminal(self._stream)
        self.enabled = enabled and self.terminal.tty and self.terminal.control
        self.rex_enabled = rex_enabled and self.enabled and self.terminal.control
        self._last_width = 0
        self._finished = False

    def emit(self, event: ProgressEvent) -> None:
        if not self.enabled:
            return
        message = _progress_message(event)
        if not message:
            return
        self._write_line(message)
        self._rex("working", message)

    def clear(self) -> None:
        if not self.enabled or self._last_width == 0:
            return
        try:
            self._stream.write("\r" + " " * self._last_width + "\r")
            self._stream.flush()
        except (OSError, ValueError):
            pass
        self._last_width = 0

    def finish(
        self,
        result: SearchResult | None = None,
        *,
        code: int = 0,
        cancelled: bool = False,
    ) -> None:
        if self._finished:
            return
        self._finished = True
        self.clear()
        if not self.rex_enabled:
            return
        if cancelled or code == 130 or (result and result.status is SearchStatus.CANCELLED):
            self._rex("idle", "Search cancelled")
            return
        if code != 0 or (result and result.status is SearchStatus.ERROR):
            message = "Search failed"
            if result and result.errors:
                message = f"Search failed: {result.errors[0].message}"
            self._rex("error", message)
            return
        if result and result.ranked:
            self._rex("done", f"Search complete: {len(result.ranked)} listing(s)")
        elif result:
            self._rex("done", "Search complete: no listings matched")
        else:
            self._rex("done", "Search complete")

    def _write_line(self, message: str) -> None:
        text = term.truncate_display(
            term.sanitize_text(message), self.terminal.width, ellipsis=self.terminal.ellipsis
        )
        width = term.display_width(text)
        padding = " " * max(0, self._last_width - width)
        try:
            self._stream.write("\r" + text + padding)
            self._stream.flush()
        except (OSError, ValueError):
            return
        self._last_width = max(self._last_width, width)

    def _rex(self, state: str, message: str) -> None:
        if not self.rex_enabled:
            return
        text = term.sanitize_text(message)
        raw = text.encode("utf-8")[:2048].decode("utf-8", errors="ignore")
        encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
        sequence = f"\x1b]7501;state={state}:app=rentroute:msg={encoded}\x1b\\"
        try:
            self._stream.write(sequence)
            self._stream.flush()
        except (OSError, ValueError):
            pass


def _format_wide_table(
    result: SearchResult, area_unit: AreaUnit, terminal: TerminalCapability
) -> str:
    headers, rows = _table_data(result, area_unit, terminal)
    widths = _column_widths(terminal, headers, rows)
    if widths is None:
        return _format_stacked(result, area_unit, terminal, details=False)
    rendered_rows = [
        _render_widths(headers, widths, terminal, header=True),
        *(_render_widths(row, widths, terminal) for row in rows),
    ]
    return "\n".join(rendered_rows)


def _table_data(
    result: SearchResult, area_unit: AreaUnit, terminal: TerminalCapability
) -> tuple[list[str], list[list[str]]]:
    aggregate = "Avg min" if result.query.aggregation.value == "weighted_mean" else "Worst min"
    headers = ["#", aggregate]
    headers.extend(f"To {index + 1}" for index in range(len(result.destinations)))
    rent_header, shared_rent = _rent_header(result)
    area_header = _area_header(area_unit, terminal)
    headers.extend([rent_header, "Rooms", area_header, "Address"])
    rows: list[list[str]] = []
    for rank, item in enumerate(result.ranked, start=1):
        row = [str(rank), _score(item)]
        row.extend(_commute_cell(result, item, index) for index in range(len(result.destinations)))
        rent_cell = (
            _amount_text(item.listing.rent.amount)
            if shared_rent
            else format_rent(item.listing.rent)
        )
        row.extend(
            [
                rent_cell,
                _rooms(item.listing),
                _area_number(item.listing.area_sqm, area_unit),
                _table_address(item.listing),
            ]
        )
        rows.append(row)
    return headers, rows


def _column_widths(
    terminal: TerminalCapability, headers: list[str], rows: list[list[str]]
) -> list[int] | None:
    natural = [
        max(term.display_width(header), *(term.display_width(row[i]) for row in rows))
        for i, header in enumerate(headers)
    ]
    if terminal.width is None:
        return natural
    gaps = 2 * (len(headers) - 1)
    minimum_address = 12
    minimum = natural[:-1] + [minimum_address]
    if sum(minimum) + gaps > terminal.width:
        return None
    available = terminal.width - gaps - sum(natural[:-1])
    if available >= natural[-1]:
        return natural
    if available < minimum_address:
        return None
    return natural[:-1] + [available]


def _render_widths(
    cells: list[str], widths: list[int], terminal: TerminalCapability, *, header: bool = False
) -> str:
    rendered: list[str] = []
    last = len(cells) - 1
    for index, (cell, width) in enumerate(zip(cells, widths, strict=True)):
        right = index != last
        if index == last:
            text = term.truncate_display(cell, width, ellipsis=terminal.ellipsis)
        else:
            text = term.pad_display(
                term.truncate_display(cell, width, ellipsis=terminal.ellipsis), width, right=right
            )
        if header:
            text = terminal.style(text, "bold")
        elif index == 1:
            text = terminal.style(text, _score_color(cell))
        rendered.append(text)
    return "  ".join(rendered).rstrip()


def _score_color(text: str) -> str:
    try:
        value = float(text.removesuffix(" min"))
    except ValueError:
        return "bold"
    if value <= 30:
        return "green"
    if value <= 60:
        return "yellow"
    return "red"


def _use_stacked(result: SearchResult, area_unit: AreaUnit, terminal: TerminalCapability) -> bool:
    if terminal.width is None:
        return False
    headers, rows = _table_data(result, area_unit, terminal)
    return _column_widths(terminal, headers, rows) is None


def _format_stacked(
    result: SearchResult,
    area_unit: AreaUnit,
    terminal: TerminalCapability,
    *,
    details: bool,
) -> str:
    blocks: list[str] = []
    width = terminal.width
    for rank, item in enumerate(result.ranked, start=1):
        lines: list[str] = []
        score_text = _score(item)
        score = _style_score(score_text, terminal)
        first_line = f"{rank}  {score_text}"
        if width is not None and term.display_width(first_line) > width:
            lines.extend(term.wrap_display(first_line, width))
        else:
            lines.append(f"{terminal.style(str(rank), 'bold')}  {score}")
        address = _full_address(item.listing) if details else _table_address(item.listing)
        lines.extend(term.wrap_display(address, width))
        if details:
            area_text = format_area(item.listing.area_sqm, area_unit, terminal=terminal)
            details_line = (
                f"Rent: {format_rent(item.listing.rent)}"
                f"{terminal.delimiter}Rooms: {_rooms(item.listing)}"
                f"{terminal.delimiter}Area: {area_text}"
            )
            lines.extend(term.wrap_display(details_line, width, indent="  "))
            if item.listing.lat is not None and item.listing.lon is not None:
                lines.extend(
                    term.wrap_display(
                        f"Coordinates: {item.listing.lat:.5f}, {item.listing.lon:.5f}",
                        width,
                        indent="  ",
                    )
                )
            url = term.safe_url(item.listing.url)
            if url:
                lines.extend(term.wrap_display(f"URL: {url}", width, indent="  "))
        else:
            area_text = format_area(item.listing.area_sqm, area_unit, terminal=terminal)
            summary_line = (
                f"{format_rent(item.listing.rent)}"
                f"{terminal.delimiter}{_rooms(item.listing)}"
                f"{terminal.delimiter}{area_text}"
            )
            lines.extend(term.wrap_display(summary_line, width, indent="  "))
        if details:
            for destination_index in range(len(result.destinations)):
                lines.extend(
                    _detail_commute_lines(result, item, destination_index, width, terminal)
                )
        else:
            commute_parts = [
                f"To {index + 1}: {_commute_cell(result, item, index)}"
                for index in range(len(result.destinations))
            ]
            if commute_parts:
                lines.extend(
                    term.wrap_display(terminal.delimiter.join(commute_parts), width, indent="  ")
                )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _detail_commute_lines(
    result: SearchResult,
    item: RankedListing,
    destination_index: int,
    width: int | None,
    terminal: TerminalCapability,
) -> list[str]:
    destination = (
        result.destinations[destination_index]
        if destination_index < len(result.destinations)
        else None
    )
    label = (
        term.sanitize_text(destination.display_name)
        if destination is not None
        else f"destination {destination_index + 1}"
    )
    state = _route_state(result, item, destination_index)
    dc = _destination_commute(item, destination_index)
    if dc is None or dc.commute is None:
        return term.wrap_display(
            f"To {destination_index + 1} ({label}): {_state_label(state)}",
            width,
            indent="  ",
        )
    commute = dc.commute
    summary = term.sanitize_text(commute.summary())
    line = (
        f"To {destination_index + 1} ({label}): {_commute_minutes(commute)} min"
        f"{terminal.delimiter}transfers {commute.transfers}"
    )
    if summary:
        line += f"{terminal.delimiter}{summary}"
    lines = term.wrap_display(line, width, indent="  ")
    for leg in commute.legs:
        name = term.sanitize_text(leg.name)
        mode = term.sanitize_text(leg.mode)
        leg_text = f"- {mode}" + (f": {name}" if name else "")
        leg_text += f" ({leg.duration_seconds / 60:.0f} min)"
        lines.extend(term.wrap_display(leg_text, width, indent="    "))
    return lines


def _route_legend(result: SearchResult, terminal: TerminalCapability) -> str:
    states = {
        _route_state(result, item, index)
        for item in result.ranked
        for index in range(len(result.destinations))
    }
    parts = []
    if "none" in states:
        parts.append("none = no route")
    if "error" in states:
        parts.append("error = failed route")
    return terminal.delimiter.join(parts)


def _departure_label(result: SearchResult, terminal: TerminalCapability) -> str:
    query = result.query
    if query.date or query.depart:
        if query.date and query.depart:
            value = f"{query.date} {query.depart}"
        elif query.date:
            value = f"{query.date} 09:00"
        else:
            value = str(query.depart)
        if query.timezone:
            value += f" {query.timezone}"
        return f"{value}{terminal.delimiter}scheduled estimates"
    return f"now{terminal.delimiter}scheduled estimates"


def _rent_header(result: SearchResult) -> tuple[str, bool]:
    known = [
        item.listing.rent
        for item in result.ranked
        if item.listing.rent.amount is not None
        and item.listing.rent.currency is not None
        and item.listing.rent.period is not RentPeriod.UNKNOWN
    ]
    if not known:
        return "Rent", False
    currencies = {money.currency for money in known}
    periods = {money.period for money in known}
    if len(currencies) == 1 and len(periods) == 1:
        currency = next(iter(currencies)) or "?"
        period = next(iter(periods))
        return f"{currency}{_PERIOD_SUFFIX[period]}", True
    return "Rent", False


def _area_header(area_unit: AreaUnit, terminal: TerminalCapability) -> str:
    if area_unit is AreaUnit.SQFT:
        return "sqft"
    return "m²" if terminal.unicode else "sqm"


def _table_address(listing: Listing) -> str:
    value = listing.address.display or _full_address(listing)
    return term.sanitize_text(value)


def _full_address(listing: Listing) -> str:
    address = listing.address
    parts: list[str] = []
    for raw in (
        address.unit,
        address.display,
        address.city,
        address.region,
        address.postal_code,
        address.country,
    ):
        value = term.sanitize_text(raw or "")
        if value and not any(_contains_component(part, value) for part in parts):
            parts.append(value)
    return ", ".join(parts) or term.sanitize_text(listing.id)


def _contains_component(text: str, value: str) -> bool:
    pattern = rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _amount_text(amount: Decimal | None) -> str:
    if amount is None:
        return "?"
    if amount == amount.to_integral_value():
        return f"{amount:,.0f}"
    return f"{amount:,.2f}"


def _area_number(area_sqm: Decimal | None, unit: AreaUnit) -> str:
    if area_sqm is None:
        return "?"
    value = area_sqm / SQM_PER_SQFT if unit is AreaUnit.SQFT else area_sqm
    rounded = value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return f"{rounded:,}"


def _score(item: RankedListing) -> str:
    if item.score_minutes is None:
        return "?"
    return f"{item.score_minutes:.1f} min"


def _style_score(text: str, terminal: TerminalCapability) -> str:
    if text == "?":
        return text
    try:
        value = float(text.removesuffix(" min"))
    except ValueError:
        return text
    if value <= 30:
        return terminal.style(text, "green", "bold")
    if value <= 60:
        return terminal.style(text, "yellow", "bold")
    return terminal.style(text, "red", "bold")


def _rooms(listing: Listing) -> str:
    if listing.bedrooms is not None:
        return f"{listing.bedrooms} bd"
    if listing.rooms_total is not None:
        return f"{_plain_decimal(listing.rooms_total)} rm"
    return "?"


def _destination_commute(item: RankedListing, index: int):
    for destination_commute in item.commutes:
        if destination_commute.destination_index == index:
            return destination_commute
    return None


def _commute_minutes(commute: Commute) -> str:
    return f"{commute.duration_seconds / 60:.0f}"


def _route_state(result: SearchResult, item: RankedListing, index: int) -> str:
    destination_commute = _destination_commute(item, index)
    if destination_commute is not None and destination_commute.commute is not None:
        return "ok"
    for issue in result.errors:
        if issue.listing_id == item.listing.id and issue.destination_index == index:
            if issue.code == "route_failed":
                return "error"
            if issue.code == "no_route":
                return "none"
    return "unknown"


def _commute_cell(result: SearchResult, item: RankedListing, index: int) -> str:
    state = _route_state(result, item, index)
    if state == "ok":
        destination_commute = _destination_commute(item, index)
        assert destination_commute is not None and destination_commute.commute is not None
        return _commute_minutes(destination_commute.commute)
    return _state_label(state)


def _state_label(state: str) -> str:
    if state == "none":
        return "none"
    if state == "error":
        return "error"
    return "?"


def _plain_decimal(value: Decimal) -> str:
    return f"{float(value):g}"


def _progress_message(event: ProgressEvent) -> str | None:
    data = event.data
    kind = event.kind
    if kind == "search_started":
        return "starting search"
    if kind == "fetch_started":
        return "fetching listings"
    if kind == "fetch_completed":
        return f"fetched {data.get('count', 0)} listings"
    if kind == "filter_completed":
        return f"filtered to {data.get('count', 0)} listings"
    if kind == "destination_resolved":
        index = int(data.get("destination_index", 0)) + 1
        return f"resolved destination {index}"
    if kind == "routing_started":
        return (
            f"routing {data.get('selected', 0)} listing(s) to "
            f"{data.get('destinations', 0)} destination(s); "
            f"{data.get('planned_calls', 0)} route calls planned"
        )
    if kind == "listing_routed":
        return f"routed {data.get('index', 0)}/{data.get('total', 0)} listings"
    if kind == "routing_completed":
        return f"routed {data.get('routed', 0)} listings; {data.get('route_calls', 0)} route calls"
    if kind == "search_completed":
        return f"search {data.get('status', 'completed')}"
    return None
