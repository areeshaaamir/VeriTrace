# OR-10: API Gateway — Correlation Request IDs & Tier-Based Rate Limiting

**Project:** Misinformation & Deepfake AI Detection System (FYP)
**Component:** `services/gateway` (FastAPI)  |  **Sprint 1**  |  **64 pytest tests passing**

## 1. Story and acceptance criteria

> As the API Gateway, I can attach a unique correlation request ID to every incoming verification request and enforce tier-based rate limits so that distributed logs remain traceable and system resources are protected.

| # | Criterion | Code | Tests |
|---|---|---|---|
| AC1 | Every request gets a UUID correlation header, propagated to downstream FastAPI services | `app/correlation/`, `app/proxy/` | `tests/correlation/`, `tests/proxy/` |
| AC2 | Requests over the limit return HTTP 429 with retry headers | `app/rate_limit/` | `tests/rate_limit/` |

Sprint 1 scope: plain FastAPI middleware (no LangGraph), existing valid `X-Request-ID` is kept, in-memory per-user/tier counter, TestClient tests. Real AI services are replaced by stubs, as in `services/image_forensics`.

## 2. Architecture

```
Client -> CorrelationIdMiddleware -> RateLimitMiddleware -> routes -> proxy -> downstream service
          keep valid ID or UUID4     tier from identity       /health   adds X-Request-ID
          echo in response           429 + Retry-After        /ping (stub)
```

| Decision | Choice | Reason |
|---|---|---|
| Middleware style | Pure ASGI | Async and streaming safe; avoids `BaseHTTPMiddleware` contextvar issues |
| Order | Correlation outermost | 429 and error responses still carry the ID |
| Incoming ID | Kept only if valid UUID | Satisfies "keep existing", blocks log injection |
| Algorithm | Sliding-window log | No burst at window boundaries |
| Storage | In-memory dict + lock | Sprint 1 requirement; Redis-ready interface |
| Testability | Injectable clock and httpx transport | Fast, deterministic tests |

## 3. One file per component

| File | Responsibility | Test file |
|---|---|---|
| `app/settings.py` | Header names, exempt paths, routes, timeout | (covered via other tests) |
| `app/tiers.py` | `TierPolicy`, tier limits, default tier | `tests/test_tiers.py` |
| `app/identity.py` | STUB: API key -> (user, tier) | `tests/test_identity.py` |
| `app/correlation/request_id.py` | Generate, validate, resolve ID; contextvar | `tests/correlation/test_request_id.py` |
| `app/correlation/middleware.py` | `CorrelationIdMiddleware` | `tests/correlation/test_middleware.py` |
| `app/correlation/logging_filter.py` | Adds `request_id` to log records | `tests/correlation/test_logging_filter.py` |
| `app/correlation/propagation.py` | `outgoing_headers()` for downstream calls | `tests/correlation/test_propagation.py` |
| `app/rate_limit/models.py` | `RateLimitResult` | (used by limiter tests) |
| `app/rate_limit/limiter.py` | `InMemoryRateLimiter` | `tests/rate_limit/test_limiter.py` |
| `app/rate_limit/headers.py` | `X-RateLimit-*`, `Retry-After` builder | `tests/rate_limit/test_headers.py` |
| `app/rate_limit/middleware.py` | `RateLimitMiddleware` (429) | `tests/rate_limit/test_middleware.py` |
| `app/proxy/routing.py` | Longest-prefix route matching | `tests/proxy/test_routing.py` |
| `app/proxy/headers.py` | Request/response header filtering | `tests/proxy/test_headers.py` |
| `app/proxy/router.py` | Reverse proxy, 404/502/504 | `tests/proxy/test_router.py` |
| `app/api/health.py`, `app/api/ping.py` | `/health`, stub `/api/v1/ping` | `tests/test_main.py` |
| `app/main.py` | `create_app()` wiring, middleware order | `tests/test_main.py` |
| `tests/fake_downstream.py` | STUB downstream microservice | used by proxy tests |
| `tests/conftest.py` | `FakeClock`, small tiers, client fixtures | — |

## 4. Work plan

| Step | Task | Done when |
|---|---|---|
| 1 | Skeleton, `requirements.txt`, `pytest.ini` | pytest collects |
| 2 | `settings.py`, `tiers.py` | Values importable |
| 3 | `correlation/request_id.py` + tests | UUID logic tested |
| 4 | `correlation/middleware.py` | Response has `X-Request-ID` |
| 5 | Logging filter and propagation helper | Logs carry the ID |
| 6 | `identity.py` stub | Tier resolved per request |
| 7 | `rate_limit/limiter.py` + tests | Limiter blocks after limit |
| 8 | `rate_limit/headers.py`, `middleware.py` | 429 with `Retry-After` |
| 9 | `proxy/` package | Downstream sees same ID |
| 10 | `main.py` wiring and order check | 429 carries ID |
| 11 | Manual curl demo, screenshots | Evidence saved |
| 12 | README and this guide | Reviewed |

## 5. Run

```bash
cd services/gateway
pip install -r requirements.txt
pytest -v
uvicorn app.main:app --port 8000
```

```bash
curl -i localhost:8000/api/v1/ping
curl -i -H "X-Request-ID: 3f2c9c1e-8b1a-4c53-9f0e-1d2a3b4c5d6e" localhost:8000/api/v1/ping
for i in 1 2 3 4 5 6; do curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/api/v1/ping; done
curl -i -H "X-API-Key: premium-key-123" localhost:8000/api/v1/ping
```

Expected 429: status 429, `Retry-After`, `X-RateLimit-Limit/Remaining/Reset/Tier`, `X-Request-ID`, body `{"detail":"Rate limit exceeded", ...}`.

## 6. Definition of Done

- [x] Every response (200, 404, 429, 502, 504) has a UUID `X-Request-ID`
- [x] Valid incoming ID kept, invalid replaced
- [x] Downstream receives the same ID (tested with a fake service)
- [x] Tiers have different limits; users counted separately
- [x] 429 includes `Retry-After` and `X-RateLimit-*`
- [x] `/health` exempt from limits
- [x] Tests pass; README and guide written
- [ ] Demo screenshots (take on your machine)

## 7. Limitations and next steps

1. In-memory counters reset on restart and are per instance. Next: Redis sliding window (Lua), same `check()` interface.
2. Identity is a stub API-key table. Next: JWT with a `tier` claim.
3. Idle keys are not purged. Next: cleanup task or Redis TTL.
4. Behind a load balancer use trusted `X-Forwarded-For`.
5. Per-endpoint cost (video analysis heavier than text).
6. JSON logs shipped to Loki or ELK; later W3C `traceparent` and OpenTelemetry.
7. Proxy buffers bodies; stream large media later.

## 8. Viva questions

- Why pure ASGI middleware? Why sliding window? Why accept a client ID and how is it made safe?
- What changes with multiple gateway instances? Why is correlation outermost?
- Why a custom gateway instead of Kong, Traefik or NGINX?

## 9. References

- FastAPI middleware: https://fastapi.tiangolo.com/tutorial/middleware/
- FastAPI testing: https://fastapi.tiangolo.com/tutorial/testing/
- Starlette middleware: https://www.starlette.io/middleware/
- Python contextvars: https://docs.python.org/3/library/contextvars.html
- Logging cookbook (filters): https://docs.python.org/3/howto/logging-cookbook.html
- HTTPX async and transports: https://www.python-httpx.org/async/ , https://www.python-httpx.org/advanced/transports/
- pytest: https://docs.pytest.org/
- HTTP 429: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/429
- Retry-After: https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Retry-After
- IETF RateLimit headers draft: https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/
- W3C Trace Context: https://www.w3.org/TR/trace-context/
- OpenTelemetry Python: https://opentelemetry.io/docs/languages/python/
- API Gateway pattern: https://learn.microsoft.com/en-us/azure/architecture/microservices/design/gateway , https://microservices.io/patterns/apigateway.html
- OWASP API Security Top 10: https://owasp.org/API-Security/
- Redis rate limiting and Lua: https://redis.io/glossary/rate-limiting/ , https://redis.io/docs/latest/develop/interact/programmability/eval-intro/
- Stripe engineering post "Scaling your API with rate limiters" (search the title)
- Source worth reading: snok/asgi-correlation-id, laurentS/slowapi, long2ice/fastapi-limiter

URLs were written from memory; verify they open before citing.
