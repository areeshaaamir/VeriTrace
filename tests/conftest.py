import time

import pytest

from orchestrator import clients, config


@pytest.fixture(autouse=True)
def local_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "MODE", "local")
    monkeypatch.setattr(config, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(clients, "transport", None)


@pytest.fixture
def slow_services(monkeypatch):
    """Makes every stub take 50 ms so parallel execution can be measured."""
    for name, (base, path, model, fn) in list(clients.SERVICES.items()):
        def slow(req, fn=fn):
            time.sleep(0.05)
            return fn(req)
        monkeypatch.setitem(clients.SERVICES, name, (base, path, model, slow))
