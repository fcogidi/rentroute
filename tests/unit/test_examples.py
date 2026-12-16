from __future__ import annotations

from examples.custom_providers import ExampleGeocoder, ExampleSource, FixedRouter
from rentroute import Destination, Hunter, SearchQuery, default_context


def test_documented_custom_providers_run_offline() -> None:
    context = default_context(env={}, cache_dir="/tmp/rentroute-example-test")
    query = SearchQuery(
        location="Exampleville",
        destinations=(Destination("Example Office"),),
    )
    result = Hunter(
        source=ExampleSource(context),
        geocoder=ExampleGeocoder(context),
        router=FixedRouter(context),
        clock=context.clock,
    ).run(query)
    assert result.ranked[0].listing.source == "example"
    assert result.ranked[0].score_seconds == 900


def test_docs_provider_example_matches_repository_example() -> None:
    from pathlib import Path

    assert Path("docs/examples/custom_providers.py").read_text(encoding="utf-8") == Path(
        "examples/custom_providers.py"
    ).read_text(encoding="utf-8")
