"""Catch-all reverse proxy that propagates the correlation ID downstream."""
from __future__ import annotations

import logging
from typing import Mapping

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from ..correlation import outgoing_headers
from ..settings import ROUTES
from .headers import filter_request_headers, filter_response_headers
from .routing import match_route

log = logging.getLogger("gateway.proxy")


def build_proxy_router(client: httpx.AsyncClient,
                       routes: Mapping[str, str] | None = None) -> APIRouter:
    routes = dict(routes if routes is not None else ROUTES)
    router = APIRouter()

    @router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                      include_in_schema=False)
    async def proxy(path: str, request: Request) -> Response:
        full_path = "/" + path
        base = match_route(full_path, routes)
        if base is None:
            raise HTTPException(status_code=404, detail="Unknown route")

        headers = outgoing_headers(filter_request_headers(request.headers))

        try:
            upstream = await client.request(
                request.method, base + full_path, headers=headers,
                params=request.query_params, content=await request.body(),
            )
        except httpx.TimeoutException:
            log.error("downstream timeout: %s", full_path)
            raise HTTPException(status_code=504, detail="Downstream service timed out")
        except httpx.RequestError:
            log.error("downstream unavailable: %s", full_path)
            raise HTTPException(status_code=502, detail="Downstream service unavailable")

        log.info("proxied %s %s -> %s", request.method, full_path, upstream.status_code)
        return Response(upstream.content, status_code=upstream.status_code,
                        headers=filter_response_headers(upstream.headers))

    return router
