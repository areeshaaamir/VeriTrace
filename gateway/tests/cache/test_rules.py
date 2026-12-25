import pytest

from app.cache.rules import can_reuse_for_similar_image, can_save, seconds_to_keep

DAY = 86400


def answer(label="false", confidence=0.9, status="ok"):
    return {"results": {"claim_verification": {"status": status}},
            "verdict": {"label": label, "confidence": confidence}}


@pytest.mark.parametrize("bad", [{}, {"results": {}}, {"error": "x", "results": {"a": {}}},
                                 answer(status="error"), answer(status="timeout")])
def test_errors_are_never_saved(bad):
    assert not can_save(bad)


def test_good_answer_is_saved():
    assert can_save(answer())


@pytest.mark.parametrize("given,seconds", [(answer(confidence=0.6), DAY), (answer(confidence=0.59), 3600),
                                           (answer(confidence=None), 3600), ({"results": {"a": {}}}, 3600)])
def test_unsure_verdicts_expire_sooner(given, seconds):
    assert seconds_to_keep(given, DAY) == seconds


@pytest.mark.parametrize("label,ok", [("Fake", True), ("misleading", True), ("authentic", False),
                                      ("true", False), (None, False)])
def test_similar_images_only_reuse_warnings(label, ok):
    assert can_reuse_for_similar_image(answer(label=label)) is ok
