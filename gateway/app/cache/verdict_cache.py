"""Find and save verdicts in Redis.

Redis is only a shortcut. If it is down, slow or holds a broken entry, we act as if
nothing was found and the normal AI check runs.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from dataclasses import dataclass

from redis.exceptions import RedisError

from . import rules
from .content import Content
from .image_look import looks_edited

log = logging.getLogger("gateway.cache")

REDIS_WAIT_SECONDS = 0.05  # stop waiting for Redis after 50 ms
REDIS_PROBLEMS = (RedisError, OSError, TimeoutError)
PERSONAL_FIELDS = {"correlation_id", "request_id"}


@dataclass(frozen=True)
class SavedVerdict:
    answer: dict
    match: str  # "exact" or "similar"
    saved_at: int


class VerdictCache:
    def __init__(self, redis, version: str = "v1", keep_seconds: int = 24 * 3600):
        self.redis = redis
        self.version = version  # change it after an AI model update to ignore old verdicts
        self.keep_seconds = keep_seconds

    # ---------- find ----------

    async def find(self, content: Content) -> SavedVerdict | None:
        return await self._find_exact(content) or await self._find_similar(content)

    async def _find_exact(self, content: Content) -> SavedVerdict | None:
        entry = await self._read(content.exact_key)
        return SavedVerdict(entry["answer"], "exact", entry["saved_at"]) if entry else None

    async def _find_similar(self, content: Content) -> SavedVerdict | None:
        look = await asyncio.to_thread(lambda: content.look)  # image work, off the main loop
        if look is None:
            return None
        entry = await self._read(content.similar_key)
        if entry is None:
            return None
        if looks_edited(look.thumbnail, base64.b64decode(entry.get("thumbnail", ""))):
            log.info("same pHash, but the image was edited: full check needed")
            return None
        return SavedVerdict(entry["answer"], "similar", entry["saved_at"])

    # ---------- save ----------

    async def save(self, content: Content, answer: dict, forever: bool = False) -> list[str]:
        """Save a verdict and return the Redis keys used. `forever` is for dataset images."""
        if not rules.can_save(answer):
            return []
        seconds = None if forever else rules.seconds_to_keep(answer, self.keep_seconds)
        entry = {"answer": remove_personal_fields(answer), "saved_at": int(time.time())}
        keys = [content.exact_key]
        await self._write(content.exact_key, entry, seconds)

        if content.look and rules.can_reuse_for_similar_image(answer):
            entry["thumbnail"] = base64.b64encode(content.look.thumbnail).decode()
            # An edited copy can share this pHash, so it must not replace the first image.
            await self._write(content.similar_key, entry, seconds, only_if_new=not forever)
            keys.append(content.similar_key)
        return [self.full_key(key) for key in keys]

    # ---------- talk to Redis ----------

    def full_key(self, key: str) -> str:
        return f"verdict:{self.version}:{key}"

    async def _read(self, key: str) -> dict | None:
        try:
            async with asyncio.timeout(REDIS_WAIT_SECONDS):
                raw = await self.redis.get(self.full_key(key))
        except REDIS_PROBLEMS as problem:
            log.warning("Redis read skipped: %s", type(problem).__name__)
            return None
        if raw is None:
            return None
        try:
            entry = json.loads(raw)
            if isinstance(entry["answer"], dict) and isinstance(entry["saved_at"], int):
                return entry
        except (ValueError, KeyError, TypeError):
            pass
        log.warning("broken cache entry ignored")
        return None

    async def _write(self, key: str, entry: dict, seconds: int | None,
                     only_if_new: bool = False) -> None:
        try:
            async with asyncio.timeout(REDIS_WAIT_SECONDS):
                await self.redis.set(self.full_key(key), json.dumps(entry), ex=seconds, nx=only_if_new)
        except REDIS_PROBLEMS as problem:
            log.warning("Redis write skipped: %s", type(problem).__name__)


def remove_personal_fields(value):
    """The first user's request ID must not be shown to the next user."""
    if isinstance(value, dict):
        return {k: remove_personal_fields(v) for k, v in value.items() if k not in PERSONAL_FIELDS}
    if isinstance(value, list):
        return [remove_personal_fields(v) for v in value]
    return value
