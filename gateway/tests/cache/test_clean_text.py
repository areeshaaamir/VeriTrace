import pytest

from app.cache.clean_text import clean_text

CLAIM = clean_text("Free fuel for 30 days")


@pytest.mark.parametrize("same", ["FREE  fuel\nfor 30 days!!", "\u201cFree fuel for 30 days.\u201d",
                                  "Free\u200b fuel for \u0663\u0660 days"])
def test_same_claim_same_text(same):
    assert clean_text(same) == CLAIM


@pytest.mark.parametrize("other", ["Free fuel for 3 days", "No free fuel for 30 days", "Free fuel for 30 days?"])
def test_changed_meaning_stays_different(other):
    assert clean_text(other) != CLAIM


def test_urdu_and_arabic_keyboard_letters_match():
    assert clean_text("\u06cc\u06c1 \u06a9\u0627\u0631") == clean_text("\u064a\u0647 \u0643\u0627\u0631\u06d4")
