import pytest

from app.tiers import DEFAULT_TIER, TIERS, TierPolicy


def test_default_tier_exists():
    assert DEFAULT_TIER in TIERS


def test_limits_increase_with_tier():
    order = ["anonymous", "free", "premium", "admin"]
    limits = [TIERS[t].limit for t in order]
    assert limits == sorted(limits) and len(set(limits)) == 4


def test_policy_is_immutable():
    with pytest.raises(Exception):
        TIERS["free"].limit = 1  # frozen dataclass


def test_policy_fields():
    p = TierPolicy(limit=2, window=10)
    assert (p.limit, p.window) == (2, 10)
