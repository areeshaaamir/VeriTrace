"""User text and OCR text are merged, with their source, before Claim Verification (NLI)."""
import httpx
import pytest

from orchestrator.app import create_app
from orchestrator.graph import Orchestrator
from orchestrator.nodes import ClaimVerificationNode, ImageForensicsNode, ProvenanceTracingNode

from .helpers import image_b64

CAPTION, OCR_TEXT = "Is this true?", "FREE FUEL FOR 30 DAYS"
IMAGE = {"image_b64": image_b64()}
FROM_USER = {"source": "user_input", "text": CAPTION}
FROM_OCR = {"source": "ocr", "text": OCR_TEXT}


class Services:
    """Fake AI services that keep the payload each one received, in order."""

    def __init__(self, forensics):
        self.received = {}
        self.graph = Orchestrator(
            image_forensics=ImageForensicsNode(self.service("image_forensics", forensics)),
            claim_verification=ClaimVerificationNode(self.service("claim_verification", {"status": "ok"})),
            provenance_tracing=ProvenanceTracingNode(self.service("provenance_tracing", {"status": "ok"})))

    def service(self, name, answer):
        async def call(payload, correlation_id):
            self.received[name] = payload
            if isinstance(answer, Exception):
                raise answer
            return answer
        return call


async def run(payload, forensics=None):
    services = Services(forensics if forensics is not None else {"status": "ok", "ocr_text": OCR_TEXT})
    return await services.graph.run(payload, "id"), services.received


async def test_scenario_1_caption_without_image():
    answer, received = await run({"text": CAPTION})
    assert list(received) == ["claim_verification", "provenance_tracing"]
    assert received["claim_verification"]["text"] == CAPTION
    assert answer["text_segments"] == [FROM_USER]


async def test_scenario_2_image_with_text_but_no_caption_is_verified_automatically():
    answer, received = await run(IMAGE)
    assert received["claim_verification"]["text"] == OCR_TEXT
    assert answer["text_segments"] == [FROM_OCR]
    assert answer["skipped"] == []


async def test_scenario_3_image_and_caption_are_merged():
    answer, received = await run({**IMAGE, "text": CAPTION})
    assert received["claim_verification"]["text"] == answer["claim_text"] == f"{CAPTION}\n{OCR_TEXT}"
    assert answer["text_segments"] == [FROM_USER, FROM_OCR]


# Tesseract returns "\n\x0c" for a picture without text.
@pytest.mark.parametrize("forensics", [
    {"status": "ok", "ocr_text": ""}, {"status": "ok", "ocr_text": " \n\x0c"},
    {"status": "ok", "ocr_text": None}, {"status": "ok"}, {"status": "ok", "ocr_text": 123},
    ["unexpected"], httpx.ReadTimeout("slow"), RuntimeError("OCR crashed"),
], ids=["empty", "blank", "null", "missing", "not-text", "bad-answer", "timeout", "failure"])
async def test_scenarios_4_and_5_no_usable_ocr_text(forensics):
    answer, received = await run({**IMAGE, "text": CAPTION}, forensics)
    assert received["claim_verification"]["text"] == CAPTION
    assert answer["text_segments"] == [FROM_USER]

    # and with no caption either, there is nothing for NLI to check
    answer, received = await run(IMAGE, forensics)
    assert "claim_verification" not in received
    assert (answer["claim_text"], answer["text_segments"]) == ("", [])


@pytest.mark.parametrize("payload", [IMAGE, {**IMAGE, "text": CAPTION}])
async def test_scenario_6_forensics_then_consolidation_then_nli(payload):
    trace = (await run(payload))[0]["trace"]
    assert trace[:3] == ["detect_modality", "image_forensics", "consolidate_text"]
    assert trace.index("claim_verification") > trace.index("consolidate_text")


async def test_scenario_7_sources_reach_nli_and_the_http_response():
    services = Services({"status": "ok", "ocr_text": f"  {OCR_TEXT}\n\x0c"})
    app = create_app(services.graph)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://o") as client:
        body = (await client.post("/orchestrate", json={**IMAGE, "text": CAPTION})).json()
    assert body["text_segments"] == [FROM_USER, FROM_OCR]
    assert services.received["claim_verification"]["text_segments"] == [FROM_USER, FROM_OCR]


async def test_scenario_8_the_other_services_still_get_the_original_payload():
    payload = {**IMAGE, "text": CAPTION}
    _, received = await run(payload)
    assert received["image_forensics"] == received["provenance_tracing"] == payload
