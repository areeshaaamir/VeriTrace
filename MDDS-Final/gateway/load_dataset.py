"""Load labelled images into Redis, so the gateway knows their verdict straight away.

The folder name is the verdict:

    dataset/fake/photo1.jpg          -> "fake"
    dataset/authentic/photo2.jpg     -> "authentic"
    dataset/digital_art/poster.jpg   -> "digital_art"

Run from the gateway folder, with Redis running:

    python load_dataset.py             load (or reload) ../dataset
    python load_dataset.py --clear     remove the dataset from Redis

Redis always ends up matching the folder: moved or deleted images are updated on reload.
Redis stores codes and verdicts, not the images themselves.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from PIL import Image
from redis.exceptions import RedisError

from app.cache import VerdictCache, connect_redis
from app.cache.content import Content
from app.settings import CACHE_VERSION, REDIS_URL

DEFAULT_FOLDER = Path(__file__).resolve().parent.parent / "dataset"
LABELS = ("fake", "authentic", "digital_art", "ai_generated", "manipulated", "misleading")
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def find_images(folder: Path) -> list[tuple[str, Path]]:
    """Return (label, file) for every image in a known label folder."""
    return [(label, file) for label in LABELS for file in sorted((folder / label).glob("*"))
            if file.suffix.lower() in IMAGE_TYPES]


def make_answer(label: str, file: Path) -> dict:
    return {
        "modality": "image",
        "results": {"dataset": {"status": "ok", "file": file.name}},
        # 1.0 because a person labelled this image; it is not an AI score.
        "verdict": {"label": label, "confidence": 1.0, "source": "dataset"},
    }


async def clear(cache: VerdictCache) -> None:
    list_key = cache.full_key("dataset-keys")
    old_keys = await cache.redis.smembers(list_key)
    await cache.redis.delete(list_key, *old_keys)


async def load(cache: VerdictCache, folder: Path) -> int:
    """Replace the dataset in Redis with the images in `folder`. Returns how many were loaded."""
    await clear(cache)
    loaded = 0
    for label, file in find_images(folder):
        try:
            with Image.open(file) as image:
                image.verify()
        except Exception:
            print(f"  SKIPPED  {file.name}: not a readable image")
            continue
        content = Content(image_bytes=file.read_bytes())
        keys = await cache.save(content, make_answer(label, file), forever=True)
        await cache.redis.sadd(cache.full_key("dataset-keys"), *keys)
        if await cache.find(content) is None:
            print(f"  FAILED   {file.name}: Redis did not save it, please run again")
            continue
        phash = content.look.phash if content.look else "none (blank image)"
        print(f"  {label:<13}{file.name:<30} pHash {phash}")
        loaded += 1
    return loaded


async def main() -> None:
    parser = argparse.ArgumentParser(description="Load labelled images into the verdict cache")
    parser.add_argument("folder", nargs="?", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("--clear", action="store_true", help="remove the dataset from Redis")
    options = parser.parse_args()

    redis = connect_redis(REDIS_URL)
    cache = VerdictCache(redis, CACHE_VERSION)
    try:
        await redis.ping()
        if options.clear:
            await clear(cache)
            print("Dataset removed from Redis")
        elif not options.folder.is_dir():
            sys.exit(f"Folder not found: {options.folder}")
        else:
            print(f"{await load(cache, options.folder)} images loaded into Redis")
    except (RedisError, OSError):
        sys.exit("Redis is not running. Start it first, then run this again.")
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
