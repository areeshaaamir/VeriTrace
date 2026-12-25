"""Labelled images are answered from Redis without calling the Orchestrator."""
import asyncio
import base64

import fakeredis
import pytest

from app.cache import VerdictCache
from load_dataset import clear, load

from test_verify import Gateway, photo


@pytest.fixture
def gw():
    g = Gateway()
    with g.client:
        yield g


def run(gw, action, *args):
    async def go():
        return await action(VerdictCache(fakeredis.aioredis.FakeRedis(server=gw.server)), *args)
    return asyncio.run(go())


def add(folder, label, name="a.jpg", image=None, quality=95):
    (folder / label).mkdir(exist_ok=True)
    (image or photo()).save(folder / label / name, quality=quality)
    return folder / label / name


def send(gw, file):
    return gw.verify({"image_b64": base64.b64encode(file.read_bytes()).decode()})


@pytest.mark.parametrize("label", ["fake", "authentic", "digital_art"])
def test_folder_name_is_the_verdict(gw, tmp_path, label):
    file = add(tmp_path, label)
    assert run(gw, load, tmp_path) == 1
    response = send(gw, file)
    assert (response.headers["X-Cache"], response.json()["verdict"]["label"]) == ("HIT", label)
    assert gw.calls == []


@pytest.mark.parametrize("label,state", [("fake", "HIT"), ("digital_art", "HIT"), ("authentic", "MISS")])
def test_compressed_copy(gw, tmp_path, label, state):
    add(tmp_path, label)
    run(gw, load, tmp_path)
    copy = add(tmp_path, "copies", quality=60)
    assert send(gw, copy).headers["X-Cache"] == state


def test_dataset_does_not_expire_and_edited_copy_does_not_replace_it(gw, tmp_path):
    add(tmp_path, "fake", "a.png")
    run(gw, load, tmp_path)
    before = {k: gw.redis().get(k) for k in gw.redis().keys("*phash*")}
    edited = photo()
    edited.paste(photo().crop((0, 540, 60, 600)), (360, 120))
    assert send(gw, add(tmp_path, "copies", "b.png", edited)).headers["X-Cache"] == "MISS"
    assert {k: gw.redis().get(k) for k in before} == before
    assert all(gw.redis().ttl(k) == -1 for k in before)


def test_reload_follows_the_folder(gw, tmp_path):
    file = add(tmp_path, "fake")
    run(gw, load, tmp_path)
    file.unlink()
    file = add(tmp_path, "authentic")
    run(gw, load, tmp_path)
    assert send(gw, file).json()["verdict"]["label"] == "authentic"
    assert gw.redis().keys("*phash*") == []  # the old "fake" pHash is gone
    run(gw, clear)
    assert gw.redis().keys() == []


def test_unreadable_file_is_skipped(gw, tmp_path, capsys):
    add(tmp_path, "fake")
    (tmp_path / "fake" / "broken.jpg").write_bytes(b"not an image")
    assert run(gw, load, tmp_path) == 1
    assert "SKIPPED  broken.jpg" in capsys.readouterr().out
