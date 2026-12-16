from __future__ import annotations

__version__ = "0.1.0"

from .api import *  # noqa: F401,F403
from .composition import (
    build_provider,
    default_cache_dir,
    default_context,
    resolve_cache_mode,
    user_agent,
)

__all__ = [
    *__import__("rentroute.api", fromlist=["__all__"]).__all__,
    "__version__",
    "build_provider",
    "default_cache_dir",
    "default_context",
    "resolve_cache_mode",
    "user_agent",
]
