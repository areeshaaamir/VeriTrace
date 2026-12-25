"""Request-ID primitives: generation, validation, and the async-safe contextvar."""
from __future__ import annotations

import contextvars
import uuid
from contextvars import Token

request_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "request_id", default=None
)


def get_request_id() -> str | None:
    return request_id_ctx.get()


def set_request_id(request_id: str) -> Token:
    return request_id_ctx.set(request_id)


def reset_request_id(token: Token) -> None:
    request_id_ctx.reset(token)


def generate_request_id() -> str:
    return str(uuid.uuid4())


def is_valid_uuid(value: str | None) -> bool:
    """Strict check so clients cannot inject arbitrary strings into logs."""
    if not value:
        return False
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


def resolve_request_id(incoming: str | None) -> str:
    """Keep the incoming ID if it is a valid UUID, otherwise generate a new one."""
    return incoming if is_valid_uuid(incoming) else generate_request_id()
