"""LangGraph routing: which services run for text, image and hybrid payloads."""
import base64
import io

import httpx
from PIL import Image

from orchestrator.app import create_app

from orchestrator.tests.helpers import Recorder, image_b64, make_orchestrator

CID = "11111111-2222-4333-8444-555555555555"


async def post(recorder: Recorder, payload: dict) -> httpx.Response:
    app = create_app(make_orchestrator(recorder))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://o") as c:
        return await c.post("/orchestrate", json=payload, headers={"X-Correlation-ID": CID})


async def test_tc01_text_only_skips_image_forensics(recorder):
    out = await make_orchestrator(recorder).run({"text": "PM announced free fuel"}, CID)
    assert out["modality"] == "text"
    assert sorted(recorder.services()) == ["claim_verification", "provenance_tracing"]
    assert out["skipped"] == ["image_forensics"]
    # both textual checks start in the same step, right after the text is consolidated
    assert out["trace"][0] == "detect_modality"
    assert sorted(out["trace"][2:4]) == ["claim_verification", "provenance_tracing"]


async def test_tc02_image_only_runs_forensics_then_provenance(recorder):
    out = await make_orchestrator(recorder).run({"image_b64": image_b64("JPEG")}, CID)
    assert out["modality"] == "image"
    assert recorder.services() == ["image_forensics", "provenance_tracing"]
    assert out["skipped"] == ["claim_verification"]


async def test_tc03_hybrid_runs_forensics_first_then_both_checks(recorder):
    out = await make_orchestrator(recorder).run({"text": "Photo of flood", "image_b64": image_b64("PNG")}, CID)
    assert out["modality"] == "hybrid"
    assert recorder.services()[0] == "image_forensics"
    assert set(out["results"]) == {"image_forensics", "claim_verification", "provenance_tracing"}
    assert out["skipped"] == []


async def test_tc04_empty_payload_rejected(recorder):
    resp = await post(recorder, {})
    assert resp.status_code == 422
    assert recorder.calls == []
    assert resp.json()["error"] == "payload has no text or image"


async def test_tc05_whitespace_text_rejected(recorder):
    resp = await post(recorder, {"text": "   \n\t "})
    assert resp.status_code == 422
    assert recorder.calls == []


async def test_tc06_corrupt_image_rejected(recorder):
    corrupt = base64.b64encode(b"definitely not an image").decode()
    resp = await post(recorder, {"text": "caption", "image_b64": corrupt})
    assert resp.status_code == 422
    assert resp.json()["error"] == "image could not be decoded"
    assert recorder.calls == []


async def test_tc07_textual_checks_wait_for_slow_forensics():
    recorder = Recorder(forensics_delay=2.0)
    await make_orchestrator(recorder).run({"text": "caption", "image_b64": image_b64()}, CID)
    forensics_end = recorder.get("image_forensics")["end"]
    assert recorder.get("claim_verification")["start"] >= forensics_end
    assert recorder.get("provenance_tracing")["start"] >= forensics_end


async def test_every_service_receives_the_same_correlation_id(recorder):
    resp = await post(recorder, {"text": "caption", "image_b64": image_b64()})
    assert resp.status_code == 200
    assert {c["correlation_id"] for c in recorder.calls} == {CID}


async def test_damaged_png_and_huge_image_are_rejected(recorder):
    damaged = bytearray(base64.b64decode(image_b64("PNG")))
    damaged[damaged.index(b"IDAT") + 8] ^= 255
    huge = io.BytesIO()
    Image.new("1", (20000, 10000)).save(huge, "PNG")
    for image in (bytes(damaged), huge.getvalue()):
        resp = await post(recorder, {"image_b64": base64.b64encode(image).decode()})
        assert (resp.status_code, resp.json()["error"]) == (422, "image could not be decoded")
    assert recorder.calls == []
