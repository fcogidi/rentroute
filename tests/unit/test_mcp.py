from __future__ import annotations

import asyncio
import json
from decimal import Decimal

import jsonschema
import pytest

mcp = pytest.importorskip("mcp")

from mcp import Client  # noqa: E402
from mcp.shared.exceptions import MCPError  # noqa: E402

from rentroute import (  # noqa: E402
    Address,
    Commute,
    GeoPoint,
    Leg,
    Listing,
    Money,
    RentPeriod,
    mcp_contract,  # noqa: E402
)
from rentroute.api.cancellation import CancelToken  # noqa: E402
from rentroute.api.context import PROVIDER_API_VERSION, ProviderMetadata  # noqa: E402
from rentroute.mcp_contract import (  # noqa: E402
    PlanInput,
    SearchInput,
    result_output_schema,
    search_query,
    validation_message,
)
from rentroute.mcp_server import (  # noqa: E402
    ServerConfig,
    _plan_result,
    build_parser,
    create_server,
)


def _schema() -> dict:
    return json.loads(open("docs/schema/result-v1.json").read())


def _provider_schema() -> dict:
    return json.loads(open("docs/schema/providers-v1.json").read())


def _run(coro):
    return asyncio.run(coro)


class FakeSource:
    metadata = ProviderMetadata(
        name="fake", api_version=PROVIDER_API_VERSION, description="fake source"
    )

    def __init__(self, context: object, **options: object) -> None:
        pass

    def fetch(self, query: object) -> list[Listing]:
        return [
            Listing(
                id="x",
                source="fake",
                url="https://example.com/listing/x",
                address=Address(display="Fake Street 1", city="Toronto"),
                lat=43.65,
                lon=-79.38,
                rent=Money(Decimal("1000"), "CAD", RentPeriod.MONTH),
                bedrooms=1,
                area_sqm=Decimal("50"),
                description="a long description that concise output omits",
                extras={"provider_extra": "omitted"},
            )
        ]


class FakeGeocoder:
    metadata = ProviderMetadata(
        name="fakegeo",
        api_version=PROVIDER_API_VERSION,
        description="fake geocoder",
        attribution="Geo attribution",
    )

    def __init__(self, context: object, **options: object) -> None:
        pass

    def geocode(self, text: str) -> GeoPoint:
        return GeoPoint(text, 43.64, -79.38)


class FakeRouter:
    metadata = ProviderMetadata(
        name="fakerouter",
        api_version=PROVIDER_API_VERSION,
        description="fake router",
        attribution="Router attribution",
    )

    def __init__(self, context: object, **options: object) -> None:
        pass

    def plan(self, origin: GeoPoint, destination: GeoPoint, depart: object = None) -> Commute:
        return Commute(15 * 60, 0, (Leg("WALK", "Corner", 5 * 60),))


def _fake_build(
    monkeypatch: pytest.MonkeyPatch,
    *,
    listings: list[Listing] | None = None,
    geocoder: type | None = None,
    router: type | None = None,
) -> None:
    source_instance = FakeSource.__new__(FakeSource)
    if listings is not None:
        source_instance.fetch = lambda query: list(listings)  # type: ignore[method-assign]
    geocoder_class = geocoder or FakeGeocoder
    router_class = router or FakeRouter

    def build(kind: str, name: str, context: object, options: object = None, *, env: object = None):
        if kind == "sources":
            return source_instance
        if kind == "geocoders":
            return geocoder_class(context)
        if kind == "routers":
            return router_class(context)
        raise AssertionError(kind)

    monkeypatch.setattr("rentroute.mcp_server.composition.build_provider", build)


def test_mcp_tool_discovery_schemas_annotations_and_provider_configuration() -> None:
    async def exercise() -> None:
        server = create_server(env={"REALTYAPI_KEY": "top-secret-value"})
        async with Client(server) as client:
            tools = await client.list_tools()
            by_name = {tool.name: tool for tool in tools.tools}
            assert set(by_name) == {"search_rentals", "plan_commute", "list_providers"}
            assert by_name["search_rentals"].title == "Search rentals"
            assert by_name["plan_commute"].title == "Plan commute"
            assert by_name["list_providers"].title == "List providers"

            search_schema = by_name["search_rentals"].input_schema
            assert search_schema["additionalProperties"] is False
            assert "cache_dir" not in search_schema["properties"]
            assert "source_options" not in search_schema["properties"]
            assert "response_format" in search_schema["properties"]
            assert "limit" in search_schema["properties"]
            assert search_schema["properties"]["limit"]["default"] is None
            assert search_schema["properties"]["max_pages"]["default"] == 5
            assert search_schema["properties"]["route_call_cap"]["default"] == 100
            assert search_schema["properties"]["cache_mode"]["enum"] == [
                "normal",
                "disabled",
                "cache_only",
            ]
            assert by_name["search_rentals"].output_schema["$ref"] == "#/$defs/search_result"
            assert by_name["plan_commute"].output_schema["$ref"] == "#/$defs/plan_result"
            assert by_name["search_rentals"].annotations.read_only_hint is False
            assert by_name["search_rentals"].annotations.open_world_hint is True
            assert by_name["list_providers"].annotations.read_only_hint is True
            assert by_name["list_providers"].annotations.open_world_hint is False

            providers = await client.call_tool("list_providers", {})
            assert providers.is_error is False
            jsonschema.validate(providers.structured_content, _provider_schema())
            assert "top-secret-value" not in json.dumps(providers.structured_content)
            names = {
                (item["kind"], item["name"]) for item in providers.structured_content["providers"]
            }
            assert ("sources", "realtorca") in names
            assert "realtorca" in providers.content[0].text

    _run(exercise())


def test_mcp_argument_validation_does_not_fabricate_domain_results() -> None:
    async def exercise() -> None:
        async with Client(create_server()) as client:
            result = await client.call_tool(
                "search_rentals",
                {
                    "location": "Toronto",
                    "destinations": [{"query": "Union"}],
                    "cache_dir": "/tmp/not-allowed",
                },
            )
            assert result.is_error is True
            assert result.structured_content is None
            assert "Invalid arguments" in result.content[0].text

            missing = await client.call_tool("search_rentals", {"location": "Toronto"})
            assert missing.is_error is True
            assert missing.structured_content is None
            assert "destinations" in missing.content[0].text

            for payload, expected in (
                (
                    {
                        "location": "Toronto",
                        "destinations": [{"query": "Union"}],
                        "max_rent": "Infinity",
                    },
                    "finite",
                ),
                (
                    {
                        "location": "Toronto",
                        "destinations": [{"query": "Union"}],
                        "max_rent": 1000,
                    },
                    "currency",
                ),
                (
                    {
                        "location": "Toronto",
                        "destinations": [{"query": "Union"}],
                        "min_area": 10,
                    },
                    "min_area_unit",
                ),
            ):
                invalid = await client.call_tool("search_rentals", payload)
                assert invalid.is_error is True
                assert invalid.structured_content is None
                assert expected in invalid.content[0].text

            with pytest.raises(MCPError):
                await client.call_tool("not_a_tool", {})

    _run(exercise())
    assert "date or time requires timezone" in validation_message(
        _validation_error(
            {
                "location": "Toronto",
                "destinations": [{"query": "Union"}],
                "departure": {"time": "09:00"},
            }
        )
    )
    assert "do-not-echo" not in validation_message(
        _validation_error(
            {
                "location": "Toronto",
                "destinations": [{"query": "Union"}],
                "secret": "do-not-echo",
            }
        )
    )


def _validation_error(payload: dict) -> Exception:
    try:
        SearchInput.model_validate(payload)
    except Exception as exc:  # pydantic ValidationError
        return exc
    raise AssertionError("payload unexpectedly validated")


def test_mcp_fatal_configuration_failure_is_error_with_structured_result(
    tmp_path,
) -> None:
    async def exercise() -> None:
        server = create_server()
        async with Client(server) as client:
            result = await client.call_tool(
                "search_rentals",
                {
                    "location": "Toronto",
                    "destinations": [{"query": "Union"}],
                },
                meta={"x": "not-a-secret"},
            )
            assert result.is_error is True
            assert result.structured_content is not None
            jsonschema.validate(result.structured_content, _schema())
            assert result.structured_content["status"] == "error"
            assert "REALTYAPI_KEY" in result.content[0].text

    _run(exercise())


def test_mcp_search_concise_detailed_no_matches_and_trusted_options(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    _fake_build(monkeypatch)
    captured: list[tuple[str, object]] = []
    original = __import__(
        "rentroute.mcp_server", fromlist=["composition"]
    ).composition.build_provider

    def capture_build(
        kind: str, name: str, context: object, options: object = None, *, env: object = None
    ):
        captured.append((kind, options))
        return original(kind, name, context, options, env=env)

    monkeypatch.setattr("rentroute.mcp_server.composition.build_provider", capture_build)
    server = create_server(
        config=ServerConfig(
            cache_dir=str(tmp_path),
            source_options={"api_key": "server-secret"},
            geocoder_options={"base_url": "https://geo.invalid"},
            router_options={"base_url": "https://route.invalid"},
        )
    )

    async def exercise() -> None:
        async with Client(server) as client:
            arguments = {
                "location": "Toronto",
                "destinations": [{"query": "Union"}],
                "source": "fake",
                "geocoder": "fakegeo",
                "router": "fakerouter",
                "max_pages": 1,
            }
            concise = await client.call_tool("search_rentals", arguments)
            detailed = await client.call_tool(
                "search_rentals", {**arguments, "response_format": "detailed"}
            )
            assert concise.is_error is False
            assert concise.structured_content is not None
            jsonschema.validate(concise.structured_content, _schema())
            assert len(concise.content[0].text) < len(detailed.content[0].text)
            assert "Fake Street 1" in concise.content[0].text
            assert "https://example.com/listing/x" in concise.content[0].text
            assert "a long description" not in concise.content[0].text
            assert "provider_extra" not in concise.content[0].text
            assert json.loads(detailed.content[0].text) == detailed.structured_content
            assert detailed.structured_content["status"] == "ok"
            assert detailed.structured_content["ranked"][0]["score_seconds"] == 900.0

    _run(exercise())
    assert ("sources", {"api_key": "server-secret"}) in captured
    assert ("geocoders", {"base_url": "https://geo.invalid"}) in captured
    assert ("routers", {"base_url": "https://route.invalid"}) in captured

    _fake_build(monkeypatch, listings=[])

    async def empty() -> None:
        async with Client(create_server()) as client:
            result = await client.call_tool(
                "search_rentals",
                {
                    "location": "Toronto",
                    "destinations": [{"query": "Union"}],
                    "source": "fake",
                    "geocoder": "fakegeo",
                    "router": "fakerouter",
                },
            )
            assert result.is_error is False
            assert result.structured_content["ranked"] == []
            assert "No listings matched." in result.content[0].text
            jsonschema.validate(result.structured_content, _schema())

    _run(empty())


def test_mcp_plan_without_listing_credentials_and_no_route_is_not_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_build(
        monkeypatch,
        router=type(
            "NoRouteRouter",
            (FakeRouter,),
            {"plan": lambda self, origin, destination, depart=None: None},
        ),
    )
    payload = _plan_result(
        mcp_contract,
        PlanInput.model_validate(
            {"origin": "Home", "destination": "Work", "geocoder": "fakegeo", "router": "fakerouter"}
        ),
        config=ServerConfig(),
        env={},
        cancel=CancelToken(),
    )
    jsonschema.validate(payload, _schema())
    assert payload["status"] == "ok"
    assert payload["attributions"] == ["Geo attribution", "Router attribution"]

    async def exercise() -> None:
        async with Client(create_server()) as client:
            result = await client.call_tool(
                "plan_commute",
                {
                    "origin": "Home",
                    "destination": "Work",
                    "geocoder": "fakegeo",
                    "router": "fakerouter",
                },
            )
            assert result.is_error is False
            assert "No route found." in result.content[0].text
            assert result.structured_content["status"] == "ok"

    _run(exercise())


def test_mcp_plan_geocode_failure_is_structured_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    class FailingGeocoder(FakeGeocoder):
        def geocode(self, text: str) -> GeoPoint | None:
            if text == "Nowhere":
                return None
            return super().geocode(text)

    _fake_build(monkeypatch, geocoder=FailingGeocoder)
    payload = _plan_result(
        mcp_contract,
        PlanInput.model_validate({"origin": "Home", "destination": "Nowhere"}),
        config=ServerConfig(cache_dir=str(tmp_path)),
        env={},
        cancel=CancelToken(),
    )
    jsonschema.validate(payload, _schema())
    assert payload["status"] == "error"
    assert payload["errors"][0]["code"] == "destination_not_found"


def test_mcp_progress_is_monotonic_and_avoids_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_build(monkeypatch)

    async def exercise() -> None:
        events: list[tuple[float, float | None, str | None]] = []

        async def progress(progress_value, total, message):
            events.append((progress_value, total, message))

        async with Client(create_server()) as client:
            result = await client.call_tool(
                "search_rentals",
                {
                    "location": "Toronto",
                    "destinations": [{"query": "Union"}],
                    "source": "fake",
                    "geocoder": "fakegeo",
                    "router": "fakerouter",
                },
                progress_callback=progress,
            )
            assert result.is_error is False

        assert len(events) >= 4
        assert any(total is not None for _, total, _ in events)
        assert all(value <= total for value, total, _ in events if total is not None)
        assert all(events[i][0] < events[i + 1][0] for i in range(len(events) - 1))
        messages = [message or "" for _, _, message in events]
        assert any("fetched 1" in message for message in messages)
        assert any("routing" in message for message in messages)
        assert "Fake Street 1" not in "\n".join(messages)
        assert "43.64" not in "\n".join(messages)

    _run(exercise())


def test_mcp_process_parser_keeps_trusted_options_out_of_tool_schema() -> None:
    args = build_parser().parse_args(
        ["--cache-dir", "/tmp/cache", "--source-option", "api_key=secret"]
    )
    assert args.cache_dir == "/tmp/cache"
    assert args.source_option == ["api_key=secret"]
    schema = SearchInput.model_json_schema()
    assert "source_options" not in schema["properties"]
    assert "cache_dir" not in schema["properties"]
    assert result_output_schema("search_result")["$ref"] == "#/$defs/search_result"
    assert result_output_schema("search_result")["type"] == "object"
    assert result_output_schema("plan_result")["type"] == "object"
    derived = SearchInput.model_validate(
        {
            "location": "Toronto",
            "destinations": [{"query": "One"}, {"query": "Two"}],
            "route_call_cap": 7,
        }
    )
    assert search_query(derived).limit == 3
    explicit = SearchInput.model_validate(
        {
            "location": "Toronto",
            "destinations": [{"query": "One"}, {"query": "Two"}],
            "route_call_cap": 7,
            "limit": 2,
        }
    )
    assert search_query(explicit).limit == 2


def test_mcp_cancellation_stops_before_next_route_call(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    import time

    import anyio

    calls: list[str] = []
    started = threading.Event()

    class SlowRouter(FakeRouter):
        def plan(self, origin: GeoPoint, destination: GeoPoint, depart: object = None) -> Commute:
            calls.append(origin.name)
            started.set()
            time.sleep(0.25)
            return Commute(900, 0, ())

    class ManyListingsSource(FakeSource):
        def fetch(self, query: object) -> list[Listing]:
            return [
                Listing(
                    id=str(index),
                    source="fake",
                    address=Address(display=f"Fake Street {index}"),
                    lat=43.65,
                    lon=-79.38,
                    rent=Money(Decimal("1000"), "CAD", RentPeriod.MONTH),
                    bedrooms=1,
                    area_sqm=Decimal("50"),
                )
                for index in range(4)
            ]

    source = ManyListingsSource.__new__(ManyListingsSource)
    source.fetch = ManyListingsSource.fetch.__get__(source, ManyListingsSource)  # type: ignore[method-assign]
    original_source = source

    def build(kind: str, name: str, context: object, options: object = None, *, env: object = None):
        if kind == "sources":
            return original_source
        if kind == "geocoders":
            return FakeGeocoder(context)
        if kind == "routers":
            return SlowRouter(context)
        raise AssertionError(kind)

    monkeypatch.setattr("rentroute.mcp_server.composition.build_provider", build)

    async def exercise() -> None:
        async with Client(create_server()) as client:
            scope = None

            async def call() -> None:
                nonlocal scope
                with anyio.CancelScope() as call_scope:
                    scope = call_scope
                    await client.call_tool(
                        "search_rentals",
                        {
                            "location": "Toronto",
                            "destinations": [{"query": "Union"}],
                            "source": "fake",
                            "geocoder": "fakegeo",
                            "router": "fakerouter",
                        },
                    )

            async with anyio.create_task_group() as task_group:
                task_group.start_soon(call)
                with anyio.fail_after(5):
                    while not started.is_set():
                        await anyio.sleep(0.01)
                assert scope is not None
                scope.cancel()

            await anyio.sleep(0.5)
            assert len(calls) == 1

    anyio.run(exercise)


def test_mcp_source_configuration_failure_is_structured() -> None:
    async def exercise() -> None:
        server = create_server(env={"REALTYAPI_KEY": "x"})
        async with Client(server) as client:
            result = await client.call_tool(
                "search_rentals",
                {
                    "location": "Toronto",
                    "country": "US",
                    "destinations": [{"query": "Union"}],
                    "source": "realtorca",
                },
            )
            assert result.is_error is True
            assert result.structured_content is not None
            jsonschema.validate(result.structured_content, _schema())
            assert result.structured_content["status"] == "error"
            assert result.structured_content["errors"][0]["code"] == "configuration_error"
            assert "Canadian locations" in result.content[0].text

    _run(exercise())


def test_mcp_plan_cancellation_stops_before_route_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading
    import time

    import anyio

    started = threading.Event()
    calls: list[str] = []

    class SlowGeocoder(FakeGeocoder):
        def geocode(self, text: str) -> GeoPoint:
            started.set()
            time.sleep(0.25)
            return super().geocode(text)

    class CountingRouter(FakeRouter):
        def plan(self, origin: GeoPoint, destination: GeoPoint, depart: object = None) -> Commute:
            calls.append(origin.name)
            return super().plan(origin, destination, depart)

    _fake_build(monkeypatch, geocoder=SlowGeocoder, router=CountingRouter)

    async def exercise() -> None:
        async with Client(create_server()) as client:
            scope = None

            async def call() -> None:
                nonlocal scope
                with anyio.CancelScope() as call_scope:
                    scope = call_scope
                    await client.call_tool(
                        "plan_commute",
                        {
                            "origin": "Home",
                            "destination": "Work",
                            "geocoder": "fakegeo",
                            "router": "fakerouter",
                        },
                    )

            async with anyio.create_task_group() as task_group:
                task_group.start_soon(call)
                with anyio.fail_after(5):
                    while not started.is_set():
                        await anyio.sleep(0.01)
                assert scope is not None
                scope.cancel()

            await anyio.sleep(0.5)
            assert calls == []

    anyio.run(exercise)
