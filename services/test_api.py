"""S1-9: the orchestrator's HTTP API."""
import pytest
from fastapi.testclient import TestClient

from orchestrator import config
from orchestrator.api import app

client = TestClient(app)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def test_text_only():
    r = client.post("/analyze", data={"text": "Government has announced free laptops for students."})
    assert r.status_code == 200
    body = r.json()
    assert body["modality"] == "TEXT_ONLY"
    assert body["skipped"] == ["image_forensics"]
    assert body["overall_verdict"] == "Supported"


def test_hybrid_upload():
    r = client.post("/analyze", data={"text": "This incident happened in Lahore yesterday."},
                    files={"image": ("protest_lahore.png", PNG, "image/png")})
    body = r.json()
    assert r.status_code == 200 and body["modality"] == "HYBRID"
    assert body["executed"][0] == "image_forensics" and body["skipped"] == []
    assert body["overall_verdict"] == "Misleading - old image, false context"


def test_image_only_upload():
    r = client.post("/analyze", files={"image": ("photo.png", PNG, "image/png")})
    assert r.json()["modality"] == "IMAGE_ONLY"
    assert r.json()["skipped"] == ["claim_verification"]


def test_wrong_file_type_rejected():
    r = client.post("/analyze", files={"image": ("doc.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 415


def test_too_large_rejected(monkeypatch):
    monkeypatch.setattr(config, "MAX_IMAGE_MB", 0.00001)
    r = client.post("/analyze", files={"image": ("big.png", PNG, "image/png")})
    assert r.status_code == 413


def test_empty_submission_rejected():
    assert client.post("/analyze", data={"text": "   "}).status_code == 422


def test_text_too_short_or_long():
    assert client.post("/analyze", data={"text": "hi"}).status_code == 422
    assert client.post("/analyze", data={"text": "x" * 2001}).status_code == 422


def test_by_reference():
    r = client.post("/analyze/by-reference", json={"text": "Minister at the rally", "image_url": "s3://bucket/ai_minister.png"})
    assert r.status_code == 200 and r.json()["overall_verdict"] == "AI-generated image"


def test_health():
    assert client.get("/health").json()["status"] == "ok"
