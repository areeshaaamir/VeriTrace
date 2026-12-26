"""Map a request path to a downstream base URL."""
from __future__ import annotations

from typing import Mapping


def match_route(path: str, routes: Mapping[str, str]) -> str | None:
    """Longest-prefix match; '/api/v1/misinfo-evil' must NOT match '/api/v1/misinfo'."""
    for prefix in sorted(routes, key=len, reverse=True):
        if path == prefix or path.startswith(prefix + "/"):
            return routes[prefix]
    return None
