"""Correlation request IDs, shared by every FastAPI service (GW-01, acceptance criterion 1).

* Every request gets an `X-Request-ID`. A valid UUID sent by the caller is kept; anything else
  is replaced by a new UUID4.
* The ID is stored in a context variable, added to every log line and returned in the response.
* Outgoing calls to other services send the same header (`outgoing_headers()`), so one ID
  follows a request through the gateway, the orchestrator and all AI services.
"""
import logging
import time
import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

HEADER = "X-Request-ID"
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")
log = logging.getLogger("mdds.http")


def is_valid(value: str | None) -> bool:
    if not value:
        return False
    try:
        return str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


def new_id() -> str:
    return str(uuid.uuid4())


def get() -> str:
    return correlation_id.get()


def outgoing_headers(cid: str | None = None) -> dict:
    cid = cid or correlation_id.get()
    return {HEADER: cid} if cid and cid != "-" else {}


class use:
    """Context manager that sets the request ID, e.g. inside a worker thread."""

    def __init__(self, cid: str | None):
        self.cid, self.token = cid, None

    def __enter__(self):
        if self.cid:
            self.token = correlation_id.set(self.cid)

    def __exit__(self, *exc):
        if self.token is not None:
            correlation_id.reset(self.token)


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get(HEADER)
        cid = incoming.lower() if is_valid(incoming) else new_id()
        token = correlation_id.set(cid)
        request.state.correlation_id = cid
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers[HEADER] = cid
            log.info("%s %s -> %s (%.1f ms)", request.method, request.url.path, response.status_code,
                     (time.perf_counter() - start) * 1000)
            return response
        finally:
            correlation_id.reset(token)


# Every log record gets the current request ID, wherever it is logged from.
_base_factory = logging.getLogRecordFactory()


def _record_factory(*args, **kwargs):
    record = _base_factory(*args, **kwargs)
    record.correlation_id = correlation_id.get()
    return record


logging.setLogRecordFactory(_record_factory)


class _ServiceName(logging.Filter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def filter(self, record):
        record.service = self.service
        return True


def setup_logging(service: str, level=logging.INFO):
    """One log format for every service, so logs can be searched by request ID."""
    handler = logging.StreamHandler()
    handler.addFilter(_ServiceName(service))
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s service=%(service)s request_id=%(correlation_id)s %(message)s"))
    root = logging.getLogger("mdds")
    root.handlers = [handler]
    root.setLevel(level)
