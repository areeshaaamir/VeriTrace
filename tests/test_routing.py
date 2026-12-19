"""Acceptance tests for OR-01: routing by modality."""
from orchestrator.graph import graph


def run(text, image):
    result = graph.invoke({"text": text, "image": image})
    log = {e["node"]: e for e in result.get("execution_log", [])}
    return result, log


# ---------- Acceptance Criterion 1 ----------
def test_ac1_text_only_goes_directly_to_claim_and_provenance():
    result, log = run("Government announced free laptops.", None)
    assert result["modality"] == "TEXT_ONLY"
    assert "claim_result" in result and "provenance_result" in result
    assert "image_result" not in result          # forensics skipped
    assert "image_forensics" not in log


def test_ac1_text_only_runs_claim_and_provenance_in_parallel(slow_services):
    _, log = run("Government announced free laptops.", None)
    c, p = log["claim_verification"], log["provenance_tracing"]
    assert c["start"] < p["end"] and p["start"] < c["end"]   # time windows overlap


# ---------- Acceptance Criterion 2 ----------
def test_ac2_hybrid_runs_forensics_before_textual_checks(slow_services):
    result, log = run("This happened in Lahore yesterday.", "news.jpg")
    assert result["modality"] == "HYBRID"
    assert {"image_result", "claim_result", "provenance_result"} <= result.keys()
    f_end = log["image_forensics"]["end"]
    assert f_end <= log["claim_verification"]["start"]
    assert f_end <= log["provenance_tracing"]["start"]


def test_ac2_hybrid_claim_verification_receives_forensics_result():
    result, _ = run("This happened in Lahore yesterday.", "news.jpg")
    assert result["claim_result"]["saw_forensics_result"] is True


def test_ac2_image_only_runs_forensics_first_and_skips_claims(slow_services):
    result, log = run("", "news.jpg")
    assert result["modality"] == "IMAGE_ONLY"
    assert "image_result" in result and "provenance_result" in result
    assert "claim_result" not in result
    assert log["image_forensics"]["end"] <= log["provenance_tracing"]["start"]


# ---------- Aggregation ----------
def test_aggregate_runs_once_after_all_services(slow_services):
    result = graph.invoke({"text": "This happened in Lahore yesterday.", "image": "protest.jpg"})
    nodes = [e["node"] for e in result["execution_log"]]
    assert nodes.count("aggregate") == 1 and nodes[-1] == "aggregate"
    assert result["final"]["overall_verdict"] == "Misleading - old image, false context"


# ---------- Edge cases ----------
def test_empty_payload_runs_no_service():
    result, log = run("", None)
    assert result["modality"] == "INVALID"
    assert list(log) == ["detect_modality"]


def test_whitespace_text_is_treated_as_no_text():
    result, _ = run("    ", "news.jpg")
    assert result["modality"] == "IMAGE_ONLY"


def test_text_none_does_not_crash():
    result, _ = run(None, "news.jpg")
    assert result["modality"] == "IMAGE_ONLY"
