"""Correlation ID shared by every service.

One ID is attached at the gateway and carried in the X-Correlation-ID header to
every downstream FastAPI service. Each service keeps it in a context variable so
that every log line it writes carries the same ID.
"""
import contextvars
import logging
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

HEADER = "X-Correlation-ID"

_current: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="-")


def get_id() -> str:
    return _current.get()


def set_id(value: str) -> contextvars.Token:
    return _current.set(value)


def reset_id(token: contextvars.Token) -> None:
    _current.reset(token)


def new_id() -> str:
    return str(uuid.uuid4())


def is_valid_uuid(value: object) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Reuse a valid client UUID, otherwise create a new UUID v4.

    The ID is stored for logging, set on request.state and echoed on the response.
    Used by the gateway and by every downstream service.
    """

    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get(HEADER)
        correlation_id = incoming if incoming and is_valid_uuid(incoming) else new_id()
        request.state.correlation_id = correlation_id
        token = set_id(correlation_id)
        try:
            response = await call_next(request)
        finally:
            reset_id(token)
        response.headers[HEADER] = correlation_id
        return response


class CorrelationIdFilter(logging.Filter):
    """Adds the current correlation ID to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_id()
        return True


_base_factory = logging.getLogRecordFactory()


def _record_factory(*args, **kwargs) -> logging.LogRecord:
    record = _base_factory(*args, **kwargs)
    record.correlation_id = get_id()
    return record


def configure_logging(level: int = logging.INFO) -> None:
    # Every record gets the ID when it is created, whichever handler prints it.
    logging.setLogRecordFactory(_record_factory)
    root = logging.getLogger()
    root.setLevel(level)
    for handler in root.handlers:
        if any(isinstance(f, CorrelationIdFilter) for f in handler.filters):
            return
    handler = logging.StreamHandler()
    handler.addFilter(CorrelationIdFilter())
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(correlation_id)s] %(name)s: %(message)s")
    )
    root.addHandler(handler)
