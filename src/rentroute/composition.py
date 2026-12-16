from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import __version__
from .api.context import ProviderContext
from .api.discovery import instantiate_provider, load_provider
from .api.errors import ConfigurationError
from .api.models import CacheMode
from .api.protocols import Clock, HttpTransport, Pacer, Sleeper
from .infra.cache import SqliteCache
from .infra.clock import SystemClock, ThreadSleeper
from .infra.http import HttpClient
from .infra.pacing import PROCESS_PACER, EndpointPacer


def resolve_cache_mode(*, disabled: bool = False, cache_only: bool = False) -> CacheMode:
    if disabled and cache_only:
        raise ConfigurationError("cache cannot be both disabled and cache-only")
    if cache_only:
        return CacheMode.CACHE_ONLY
    if disabled:
        return CacheMode.DISABLED
    return CacheMode.NORMAL


def parse_provider_options(values: list[str] | tuple[str, ...] | None) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in values or ():
        if "=" not in raw:
            raise ConfigurationError(
                "invalid provider option; expected KEY=VALUE and do not put secrets in the key"
            )
        key, value = raw.split("=", 1)
        if not key.strip():
            raise ConfigurationError("invalid provider option; KEY cannot be empty")
        result[key.strip()] = value
    return result


def default_cache_dir(env: Mapping[str, str] | None = None) -> Path:
    values = env or {}
    override = values.get("RENTROUTE_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    base = values.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "rentroute"


def user_agent(env: Mapping[str, str] | None = None) -> str:
    values = env or {}
    override = values.get("RENTROUTE_USER_AGENT")
    if override:
        return override
    contact = values.get("RENTROUTE_CONTACT") or "https://github.com/rentroute/rentroute"
    return f"RentRoute/{__version__} (contact: {contact})"


def default_context(
    *,
    cache_dir: str | Path | None = None,
    cache_mode: CacheMode = CacheMode.NORMAL,
    env: Mapping[str, str] | None = None,
    user_agent_value: str | None = None,
    clock: Clock | None = None,
    sleeper: Sleeper | None = None,
    pacer: Pacer | None = None,
    http: HttpTransport | None = None,
) -> ProviderContext:
    values = env or {}
    custom_clock = clock is not None
    custom_sleeper = sleeper is not None
    clock = clock or SystemClock()
    sleeper = sleeper or ThreadSleeper()
    if pacer is None:
        pacer = (
            PROCESS_PACER if not (custom_clock or custom_sleeper) else EndpointPacer(clock, sleeper)
        )
    agent = user_agent_value or user_agent(values)
    transport = http or HttpClient(agent, sleeper=sleeper)
    path = Path(cache_dir) if cache_dir is not None else default_cache_dir(values)
    cache = SqliteCache(path / "cache.sqlite3", mode=cache_mode, clock=clock)
    return ProviderContext(
        http=transport,
        cache=cache,
        clock=clock,
        sleeper=sleeper,
        pacer=pacer,
        user_agent=agent,
        cache_mode=cache_mode,
    )


def build_providers(
    context: ProviderContext,
    *,
    source: str,
    geocoder: str,
    router: str,
    source_options: Mapping[str, Any] | None = None,
    geocoder_options: Mapping[str, Any] | None = None,
    router_options: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[Any, Any, Any]:
    values = env or {}
    return (
        build_provider("sources", source, context, source_options, env=values),
        build_provider("geocoders", geocoder, context, geocoder_options, env=values),
        build_provider("routers", router, context, router_options, env=values),
    )


def build_provider(
    kind: str,
    name: str,
    context: ProviderContext,
    options: Mapping[str, Any] | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> Any:
    factory, metadata = load_provider(kind, name)
    merged = dict(options or {})
    values = env or {}
    for option_name, variable_name in metadata.env.items():
        if option_name not in merged and values.get(variable_name):
            merged[option_name] = values[variable_name]
    missing = [
        option_name
        for option_name in metadata.config
        if not str(merged.get(option_name, "")).strip()
    ]
    if missing:
        hints = []
        for option_name in missing:
            environment_name = metadata.env.get(option_name)
            if environment_name:
                hints.append(f"set {environment_name} or pass {option_name}=VALUE")
            else:
                hints.append(f"pass {option_name}=VALUE")
        raise ConfigurationError(
            f"missing required {kind[:-1]} configuration for {metadata.name!r}: "
            f"{', '.join(missing)} ({'; '.join(hints)})"
        )
    return instantiate_provider(kind, factory, metadata, context, merged)
