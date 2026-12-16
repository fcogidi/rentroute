from __future__ import annotations

import base64
import io
from decimal import Decimal

from rentroute.api.models import (
    Address,
    Aggregation,
    AreaUnit,
    Commute,
    Destination,
    DestinationCommute,
    GeoPoint,
    Issue,
    Leg,
    Listing,
    Money,
    RankedListing,
    RentPeriod,
    ResolvedDestination,
    SearchQuery,
    SearchResult,
)
from rentroute.api.progress import ProgressEvent
from rentroute.cli_output import ConsoleProgress, render_report
from rentroute.terminal import (
    TerminalCapability,
    detect_terminal,
    display_width,
    safe_url,
    sanitize_text,
    strip_ansi,
    truncate_display,
    wrap_display,
)


class TtyStream(io.StringIO):
    def __init__(self, encoding: str = "utf-8") -> None:
        super().__init__()
        self._encoding = encoding

    @property
    def encoding(self) -> str:
        return self._encoding

    def isatty(self) -> bool:
        return True


def terminal(width: int, *, color: bool = False, unicode: bool = True) -> TerminalCapability:
    return TerminalCapability(
        tty=True,
        width=width,
        encoding="utf-8",
        unicode=unicode,
        color=color,
        control=True,
    )


def result(*, failed: bool = False) -> SearchResult:
    listing = Listing(
        id="1",
        source="fake",
        url="https://example.com/listing/1",
        address=Address(
            display="2210 - 2221 Yonge Street, Toronto",
            city="Toronto",
            region="ON",
            postal_code="M4S 2C6",
            country="CA",
        ),
        lat=43.7045,
        lon=-79.3986,
        rent=Money(Decimal("2500"), "CAD", RentPeriod.MONTH),
        bedrooms=2,
        area_sqm=Decimal("50"),
        description="description omitted in summary",
        extras={"secret_extra": "omitted"},
    )
    commute = Commute(
        30 * 60,
        1,
        (Leg("WALK", "Corner", 5 * 60), Leg("TRANSIT", "Line 1", 25 * 60)),
    )
    query = SearchQuery(
        location="Toronto",
        destinations=(
            Destination("Union Station, Toronto"),
            Destination("Toronto City Hall", weight=Decimal("2")),
        ),
        date="2026-12-20",
        depart="09:00",
        timezone="America/Toronto",
        aggregation=Aggregation.WEIGHTED_MEAN,
    )
    issue = Issue(
        "route_failed" if failed else "no_route",
        "route failed" if failed else "no route",
        listing_id="1",
        destination_index=1,
    )
    return SearchResult(
        query=query,
        destinations=(
            ResolvedDestination(
                "Union Station",
                "Union Station",
                Decimal("1"),
                GeoPoint("Union Station", 43.6452, -79.3816),
            ),
            ResolvedDestination(
                "Toronto City Hall",
                "Toronto City Hall",
                Decimal("2"),
                GeoPoint("Toronto City Hall", 43.6532, -79.3832),
            ),
        ),
        ranked=(
            RankedListing(
                listing,
                (DestinationCommute(0, commute), DestinationCommute(1, None)),
                Decimal("1710"),
            ),
        ),
        counts={
            "fetched": 200,
            "after_filters": 20,
            "selected": 2,
            "routed": 2,
            "final": 1,
            "route_calls": 4,
            "route_call_budget": 50,
        },
        errors=(issue,),
        attributions=("Realtor.ca data via RealtyAPI (https://www.realtyapi.io)",),
    )


def test_terminal_detection_handles_capabilities_and_display_width() -> None:
    stream = TtyStream()
    capable = detect_terminal(stream, env={"COLUMNS": "80", "TERM": "xterm-256color"})
    assert capable.width == 80
    assert capable.unicode is True
    assert capable.color is True
    assert capable.control is True

    assert detect_terminal(stream, env={"COLUMNS": "80"}, no_color=True).color is False
    assert detect_terminal(stream, env={"COLUMNS": "80", "NO_COLOR": "1"}).color is False
    dumb = detect_terminal(stream, env={"COLUMNS": "80", "TERM": "dumb"})
    assert dumb.unicode is False and dumb.color is False and dumb.control is False
    assert detect_terminal(TtyStream("ascii"), env={"COLUMNS": "80"}).unicode is False

    assert sanitize_text("bad\x1b[31m\nvalue") == "bad value"
    assert safe_url("https://example.test/listing") == "https://example.test/listing"
    assert safe_url("https://user:pass@example.test/listing") is None
    assert display_width("e\u0301") == 1
    assert display_width("漢") == 2
    assert truncate_display("Calle Mayor 1, Madrid", 10).endswith("…")
    wrapped = wrap_display("one two three four five", 8, indent="  ")
    assert all(display_width(line) <= 8 for line in wrapped)


def test_render_report_adapts_width_details_colors_and_states() -> None:
    report = result()
    for width in (80, 40):
        text = render_report(
            report,
            AreaUnit.SQM,
            terminal=terminal(width),
            source="realtorca",
        )
        assert all(display_width(line) <= width for line in text.splitlines())
        assert "1 = Union Station (weight 1)" in text
        if width == 80:
            assert "Departure 2026-12-20 09:00 America/Toronto · scheduled estimates" in text
            assert "Avg min" in text
        assert "https://example.com/listing/1" not in text
        assert "Line 1" not in text
        assert "none = no route" in text
        assert "Sources: Realtor.ca data via RealtyAPI" in text

    detailed = render_report(
        result(),
        AreaUnit.SQM,
        terminal=terminal(40),
        details=True,
        source="realtorca",
    )
    flat = " ".join(detailed.split())
    assert "2210 - 2221 Yonge Street, Toronto, ON, M4S 2C6, CA" in flat
    assert "URL: https://example.com/listing/1" in flat
    assert "Line 1" in flat
    assert "WALK: Corner" in flat
    assert "Coordinates: 43.70450, -79.39860" in flat
    assert "description omitted in summary" not in detailed
    assert all(display_width(line) <= 40 for line in detailed.splitlines())

    colored = render_report(
        result(failed=True),
        AreaUnit.SQM,
        terminal=terminal(80, color=True),
        source="realtorca",
    )
    assert "\x1b[" in colored
    assert "error = failed route" in colored
    plain = render_report(
        result(failed=True),
        AreaUnit.SQM,
        terminal=terminal(80, color=False),
        source="realtorca",
    )
    assert "\x1b[" not in plain
    assert strip_ansi(colored) == plain


def test_console_progress_uses_one_line_and_rex_protocol() -> None:
    stream = TtyStream()
    terminal_info = detect_terminal(stream, env={"COLUMNS": "80"})
    progress = ConsoleProgress(stream, terminal=terminal_info)
    progress.emit(ProgressEvent("fetch_started", "fetching listings"))
    progress.emit(ProgressEvent("fetch_completed", "listings fetched", {"count": 3}))
    progress.finish(result(), code=0)
    output = stream.getvalue()
    assert "\r" in output
    assert "==> " not in output
    sequences = [part for part in output.split("\x1b]7501;")[1:]]
    assert len(sequences) >= 2
    assert sequences[0].startswith("state=working:app=rentroute:msg=")
    assert sequences[-1].startswith("state=done:app=rentroute:msg=")
    encoded = sequences[-1].split("msg=", 1)[1].split("\x1b\\", 1)[0]
    assert b"Search complete" in base64.b64decode(encoded)

    cancelled_stream = TtyStream()
    cancelled = ConsoleProgress(
        cancelled_stream,
        terminal=detect_terminal(cancelled_stream, env={"COLUMNS": "80"}),
    )
    cancelled.finish(None, code=130)
    assert "state=idle:app=rentroute:msg=" in cancelled_stream.getvalue()

    error_stream = TtyStream()
    error = ConsoleProgress(
        error_stream,
        terminal=detect_terminal(error_stream, env={"COLUMNS": "80"}),
    )
    error.finish(result(), code=1)
    assert "state=error:app=rentroute:msg=" in error_stream.getvalue()


def test_progress_is_disabled_for_redirected_output() -> None:
    stream = TtyStream()
    progress = ConsoleProgress(
        stream,
        terminal=TerminalCapability(
            tty=False,
            width=None,
            encoding="utf-8",
            unicode=True,
            color=False,
            control=False,
        ),
    )
    progress.emit(ProgressEvent("fetch_started", "fetching listings"))
    progress.finish(result())
    assert stream.getvalue() == ""
