from __future__ import annotations

import argparse
import importlib.metadata
import os
import sqlite3
import sys
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from . import __version__, composition
from .api.discovery import ENTRY_POINT_GROUPS, list_providers
from .api.errors import (
    ConfigurationError,
    RentRouteError,
    ValidationError,
)
from .api.models import (
    Aggregation,
    AreaUnit,
    Destination,
    Issue,
    SearchQuery,
    SearchResult,
    SearchStatus,
)
from .api.pipeline import Hunter
from .api.progress import NullProgress, Progress
from .api.schedule import resolve_departure
from .api.validation import validate_query
from .cli_output import (
    ConsoleProgress,
    render_report,
    write_json,
)
from .infra.cache import SqliteCache
from .terminal import (
    TerminalCapability,
    detect_terminal,
    sanitize_text,
)

_SEARCH_EXAMPLES = """\
Examples:
  rentroute search --location "Downtown Toronto" \
    --destination "Union Station, Toronto" --max-commute 30 \
    --max-rent 2800 --currency CAD --limit 5
  rentroute search --source idealista --country ES --location "Madrid" \
    --destination "Puerta del Sol, Madrid" --max-commute 30 --limit 5
  rentroute search --location "Toronto" --destination "Union Station, Toronto" \
    --destination "Toronto City Hall" --weight 2 --weight 1
  rentroute search --location "Toronto" --destination "Union Station, Toronto" \
    --json - --quiet
"""


def build_parser() -> argparse.ArgumentParser:
    provider_help = _installed_provider_names()
    epilog = "\n".join(part for part in (provider_help, "Use --help for command options.") if part)
    parser = argparse.ArgumentParser(
        prog="rentroute",
        description="Rank rental listings by scheduled door-to-door public-transit commute time.",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"rentroute {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    search = subparsers.add_parser(
        "search",
        help="search rentals and rank by commute",
        description="Search one listing source and rank rentals by scheduled transit commute.",
        epilog=_SEARCH_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    search.set_defaults(_command_parser=search)
    _add_search_args(search)

    providers = subparsers.add_parser("providers", help="list installed providers")
    providers.add_argument("--kind", choices=list(ENTRY_POINT_GROUPS), default=None)

    cache = subparsers.add_parser("cache", help="manage the local cache")
    cache.set_defaults(_command_parser=cache)
    cache_sub = cache.add_subparsers(dest="cache_command")
    clear = cache_sub.add_parser("clear", help="delete cached provider outputs")
    clear.add_argument("--cache-dir", default=None, help="cache directory override")
    return parser


def _add_search_args(parser: argparse.ArgumentParser) -> None:
    places = parser.add_argument_group("location and destinations")
    places.add_argument(
        "--location",
        default="",
        metavar="TEXT",
        help="neighborhood, city, or address for the listing source",
    )
    places.add_argument(
        "--country",
        default=None,
        metavar="CODE",
        help="ISO 3166-1 alpha-2 country code; required by idealista",
    )
    places.add_argument(
        "--destination",
        action="append",
        default=[],
        metavar="QUERY",
        help="destination place query; repeat for one to three destinations",
    )
    places.add_argument(
        "--weight",
        action="append",
        default=[],
        type=_weight_arg,
        metavar="N",
        help="positive destination weight (default 1); repeat to match --destination order",
    )

    departure = parser.add_argument_group("departure")
    departure.add_argument(
        "--depart",
        default=None,
        metavar="HH:MM",
        help="local departure time; requires --tz",
    )
    departure.add_argument(
        "--date",
        default=None,
        metavar="YYYY-MM-DD",
        help="future departure date; requires --tz; defaults to 09:00 without --depart",
    )
    departure.add_argument(
        "--tz",
        default=None,
        metavar="ZONE",
        help="IANA timezone required by --date or --depart, e.g. America/Toronto",
    )

    filters = parser.add_argument_group("filters")
    filters.add_argument(
        "--max-rent",
        default=None,
        metavar="AMOUNT",
        help="monthly rent ceiling; requires --currency",
    )
    filters.add_argument(
        "--currency",
        default=None,
        metavar="CODE",
        help="ISO 4217 rent currency required by --max-rent, e.g. CAD",
    )
    filters.add_argument(
        "--min-bedrooms",
        type=int,
        default=None,
        metavar="N",
        help="minimum bedrooms; listings with unknown bedrooms are retained",
    )
    filters.add_argument(
        "--min-bathrooms",
        default=None,
        metavar="N",
        help="minimum bathrooms; listings with unknown bathrooms are retained",
    )
    filters.add_argument(
        "--min-area",
        default=None,
        metavar="N",
        help="minimum area; requires --area-unit sqm or sqft",
    )
    filters.add_argument(
        "--area-unit",
        choices=["sqm", "sqft"],
        default=None,
        help="unit for --min-area",
    )
    filters.add_argument(
        "--area-display",
        choices=["source", "sqm", "sqft"],
        default="source",
        help="area unit in the table (default source); JSON always uses square metres",
    )
    filters.add_argument(
        "--property-type",
        default=None,
        metavar="TYPE",
        help="case-insensitive label filter; listings with unknown labels are retained",
    )
    filters.add_argument(
        "--keyword",
        action="append",
        default=[],
        metavar="KW",
        help="required keyword; repeat for multiple keywords",
    )
    filters.add_argument(
        "--max-commute",
        default=None,
        metavar="MIN",
        help="drop listings without a known commute within this limit to every destination",
    )

    providers = parser.add_argument_group("providers and limits")
    providers.add_argument(
        "--source",
        default="realtorca",
        metavar="NAME",
        help="listing source name (default realtorca; see 'rentroute providers')",
    )
    providers.add_argument(
        "--source-option",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="repeatable source option; prefer environment variables for credentials",
    )
    providers.add_argument(
        "--geocoder",
        default="transitous",
        metavar="NAME",
        help="geocoder name (default transitous)",
    )
    providers.add_argument(
        "--geocoder-option",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="repeatable geocoder option",
    )
    providers.add_argument(
        "--router",
        default="transitous",
        metavar="NAME",
        help="router name (default transitous)",
    )
    providers.add_argument(
        "--router-option",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="repeatable router option",
    )
    providers.add_argument(
        "--limit",
        type=int,
        default=25,
        metavar="N",
        help="maximum listings selected for routing (default 25)",
    )
    providers.add_argument(
        "--max-pages",
        type=int,
        default=2,
        metavar="N",
        help="maximum listing pages fetched (default 2)",
    )
    providers.add_argument(
        "--aggregation",
        choices=[item.value for item in Aggregation],
        default=Aggregation.WEIGHTED_MEAN.value,
        help="aggregate commute mode: weighted_mean (default) or worst",
    )
    providers.add_argument(
        "--route-call-cap",
        type=int,
        default=50,
        metavar="N",
        help="route-call budget before cache hits (default 50)",
    )

    output = parser.add_argument_group("output")
    output.add_argument(
        "--json",
        default=None,
        metavar="FILE",
        help="write shared JSON; use - for stdout; display-only options are ignored",
    )
    output.add_argument(
        "--quiet",
        action="store_true",
        help="suppress interactive progress and status reports",
    )
    output.add_argument(
        "--details",
        action="store_true",
        help="show stacked records with full addresses, URLs, route legs, and coordinates",
    )
    output.add_argument(
        "--no-color",
        action="store_true",
        help="disable ANSI color and emphasis without changing layout",
    )

    cache = parser.add_argument_group("cache")
    cache.add_argument("--cache-dir", default=None, metavar="DIR", help="cache directory override")
    cache.add_argument("--no-cache", action="store_true", help="disable cache reads and writes")
    cache.add_argument(
        "--cache-only",
        action="store_true",
        help="use cache only; make no network calls",
    )


def _main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    values = os.environ if env is None else env
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return _exit_code(exc)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "providers":
        return _run_providers(args)
    if args.command == "cache":
        if args.cache_command == "clear":
            try:
                cache_dir = args.cache_dir or composition.default_cache_dir(values)
                SqliteCache(os.path.join(str(cache_dir), "cache.sqlite3")).clear()
            except (OSError, sqlite3.Error) as exc:
                _print_stderr(f"error: {sanitize_text(str(exc))}")
                return 1
            _print_stdout(f"Cache cleared: {sanitize_text(str(cache_dir))}")
            return 0
        args._command_parser.print_help(sys.stderr)
        _print_stderr("error: choose a cache command; try 'rentroute cache --help'")
        return 2

    if not args.destination:
        _print_stderr(
            "error: at least one --destination is required; use 'rentroute search --help'"
        )
        args._command_parser.print_help(sys.stderr)
        return 2

    stdout_cap = detect_terminal(sys.stdout, env=values, no_color=args.no_color)
    stderr_cap = detect_terminal(sys.stderr, env=values, no_color=args.no_color)
    progress = ConsoleProgress(
        sys.stderr,
        terminal=stderr_cap,
        enabled=not args.quiet,
        rex_enabled=not args.json,
    )

    try:
        result, source_area_unit = execute_search(args, env=values, progress=progress)
    except ValidationError as exc:
        progress.finish(None, code=2)
        _print_error(_with_cli_hint(str(exc), "validation_error"), stderr_cap)
        return 2
    except ConfigurationError as exc:
        progress.finish(None, code=1)
        _print_error(str(exc), stderr_cap)
        return 1
    except RentRouteError as exc:
        progress.finish(None, code=1)
        _print_error(str(exc), stderr_cap)
        return 1
    except OSError as exc:
        progress.finish(None, code=1)
        _print_error(str(exc), stderr_cap)
        return 1
    except KeyboardInterrupt:
        progress.finish(None, cancelled=True)
        _print_error("interrupted", stderr_cap)
        return 130

    final_code = _result_exit_code(result)
    area_unit = _display_area_unit(args.area_display, source_area_unit)
    try:
        progress.finish(result, code=final_code)
    except KeyboardInterrupt:
        _print_error("interrupted", stderr_cap)
        return 130

    try:
        if args.json:
            try:
                write_json(result, args.json)
            except BrokenPipeError:
                _silence_broken_pipe()
                return 0
            except OSError as exc:
                _print_error(f"could not write JSON: {exc}", stderr_cap)
                return 1
        elif result.status is not SearchStatus.ERROR:
            _print_stdout(
                render_report(
                    result,
                    area_unit,
                    terminal=stdout_cap,
                    details=args.details,
                    source=args.source,
                )
            )
        for warning in result.warnings:
            label = stderr_cap.style("warning:", "yellow")
            _print_stderr(f"{label} {sanitize_text(warning.message)}")
        for error in result.errors:
            label = stderr_cap.style("error:", "red")
            message = _with_cli_hint(error.message, error.code)
            _print_stderr(f"{label} {sanitize_text(message)}")
    except BrokenPipeError:
        _silence_broken_pipe()
        return 0

    return final_code


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    try:
        return _main(argv, env)
    except BrokenPipeError:
        _silence_broken_pipe()
        return 0


def execute_search(
    args: argparse.Namespace,
    *,
    env: Mapping[str, str] | None = None,
    progress: Progress | None = None,
) -> tuple[SearchResult, AreaUnit]:
    query = _make_query(args)
    values = os.environ if env is None else env
    try:
        validate_query(query)
        cache_mode = composition.resolve_cache_mode(
            disabled=args.no_cache, cache_only=args.cache_only
        )
        context = composition.default_context(
            cache_dir=args.cache_dir,
            cache_mode=cache_mode,
            env=values,
        )
        resolve_departure(
            query.depart,
            query.date,
            query.timezone,
            now=context.clock.now(),
        )
        source, geocoder, router = composition.build_providers(
            context,
            source=args.source,
            geocoder=args.geocoder,
            router=args.router,
            source_options=composition.parse_provider_options(args.source_option),
            geocoder_options=composition.parse_provider_options(args.geocoder_option),
            router_options=composition.parse_provider_options(args.router_option),
            env=values,
        )
    except RentRouteError as exc:
        code = (
            "validation_error"
            if isinstance(exc, ValidationError)
            else "configuration_error"
            if isinstance(exc, ConfigurationError)
            else "provider_error"
        )
        result = SearchResult(
            query=query,
            status=SearchStatus.ERROR,
            errors=(Issue(code, str(exc)),),
        )
        return result, AreaUnit.SQM

    metadata = getattr(source, "metadata", None)
    area_unit = getattr(metadata, "area_unit", None) or AreaUnit.SQM
    hunter = Hunter(
        source=source,
        geocoder=geocoder,
        router=router,
        progress=progress or NullProgress(),
        clock=context.clock,
    )
    return hunter.run(query), area_unit


def _make_query(args: argparse.Namespace) -> SearchQuery:
    if not args.destination:
        raise ValidationError("at least one --destination is required")
    destination_queries = list(args.destination)
    if args.weight:
        if len(args.weight) != len(destination_queries):
            raise ValidationError("--weight count must match --destination count")
        weights = list(args.weight)
    else:
        weights = [Decimal(1)] * len(destination_queries)
    try:
        destinations = tuple(
            Destination(query=query, weight=weight)
            for query, weight in zip(destination_queries, weights, strict=True)
        )
        return SearchQuery(
            location=args.location,
            country=args.country,
            destinations=destinations,
            depart=args.depart,
            date=args.date,
            timezone=args.tz,
            max_rent=_decimal_arg(args.max_rent, "--max-rent"),
            rent_currency=args.currency,
            min_bedrooms=args.min_bedrooms,
            min_bathrooms=_decimal_arg(args.min_bathrooms, "--min-bathrooms"),
            min_area=_decimal_arg(args.min_area, "--min-area"),
            min_area_unit=AreaUnit(args.area_unit) if args.area_unit else None,
            property_type=args.property_type,
            keywords=tuple(args.keyword),
            max_commute_minutes=_decimal_arg(args.max_commute, "--max-commute"),
            limit=args.limit,
            max_pages=args.max_pages,
            aggregation=Aggregation(args.aggregation),
            route_call_cap=args.route_call_cap,
        )
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError(str(exc)) from exc


def _weight_arg(value: str) -> Decimal:
    try:
        weight = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("must be a number") from None
    if not weight.is_finite():
        raise argparse.ArgumentTypeError("must be a finite number")
    return weight


def _decimal_arg(value: str | None, name: str) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        raise ValidationError(f"{name} must be a number") from None
    if not parsed.is_finite():
        raise ValidationError(f"{name} must be a finite number")
    return parsed


def _display_area_unit(value: str, source_unit: AreaUnit) -> AreaUnit:
    if value == "sqft":
        return AreaUnit.SQFT
    if value == "sqm":
        return AreaUnit.SQM
    return source_unit


def _result_exit_code(result: SearchResult) -> int:
    if result.status is SearchStatus.CANCELLED:
        return 130
    if result.status is SearchStatus.ERROR:
        code = result.errors[0].code if result.errors else ""
        if code in {"validation_error", "route_budget"}:
            return 2
        return 1
    return 0


def _with_cli_hint(message: str, code: str) -> str:
    if code != "validation_error":
        return message
    lowered = message.casefold()
    if "timezone" in lowered:
        return f"{message} Use --tz with an IANA name such as America/Toronto."
    if lowered.startswith("country must"):
        return f"{message} Use --country with a two-letter ISO 3166-1 code."
    if lowered.startswith(("a rent ceiling", "maximum rent", "rent currency")):
        return f"{message} Use --currency with a three-letter ISO 4217 code."
    if lowered.startswith("minimum area"):
        return f"{message} Use --min-area with --area-unit sqm or sqft."
    if lowered.startswith("maximum commute"):
        return f"{message} Use a positive --max-commute value."
    if lowered == "limit must be positive":
        return f"{message} Use a positive --limit value."
    if lowered == "max_pages must be positive":
        return f"{message} Use a positive --max-pages value."
    if lowered == "route_call_cap must be positive":
        return f"{message} Use a positive --route-call-cap value."
    if lowered == "provide between one and three destinations":
        return f"{message} Use one to three --destination options."
    return message


def _print_error(message: str, terminal: TerminalCapability) -> None:
    _print_stderr(f"{terminal.style('error:', 'red')} {sanitize_text(message)}")


def _exit_code(exc: SystemExit) -> int:
    code = exc.code
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    return 1


def _silence_broken_pipe() -> None:
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (AttributeError, OSError, ValueError):
        pass


def _safe_stream_text(text: str, stream: object) -> str:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
    except LookupError:
        return text
    except UnicodeEncodeError:
        return text.encode(encoding, errors="replace").decode(encoding, errors="replace")
    return text


def _print_stdout(text: str) -> None:
    print(_safe_stream_text(text, sys.stdout))


def _print_stderr(text: str) -> None:
    print(_safe_stream_text(text, sys.stderr), file=sys.stderr)


def _run_providers(args: argparse.Namespace) -> int:
    providers = list_providers(args.kind)
    current = None
    for provider in providers:
        if provider.kind != current:
            current = provider.kind
            _print_stdout(f"{current}:")
        name = sanitize_text(provider.name)
        if provider.error:
            _print_stdout(f"  {name}: error: {sanitize_text(provider.error)}")
            continue
        metadata = provider.metadata
        assert metadata is not None
        details = []
        if metadata.config:
            details.append("config: " + ", ".join(sanitize_text(item) for item in metadata.config))
        if metadata.markets:
            details.append(
                "markets: " + ", ".join(sanitize_text(item) for item in metadata.markets)
            )
        if metadata.experimental:
            details.append("experimental")
        suffix = f" [{'; '.join(details)}]" if details else ""
        _print_stdout(f"  {name} - {sanitize_text(metadata.description)}{suffix}")
    if not providers:
        _print_stdout("No providers installed.")
    return 0


def _installed_provider_names() -> str:
    lines = []
    for kind, group in ENTRY_POINT_GROUPS.items():
        try:
            names = sorted({entry.name for entry in importlib.metadata.entry_points(group=group)})
        except Exception:
            names = []
        if names:
            lines.append(f"{kind}: {', '.join(names)}")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
