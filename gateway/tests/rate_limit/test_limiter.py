from app.rate_limit import InMemoryRateLimiter
from app.tiers import TierPolicy


def test_counts_and_blocks(small_tiers, clock):
    lim = InMemoryRateLimiter(small_tiers, clock)
    results = [lim.check("k", "anonymous") for _ in range(4)]
    assert [r.allowed for r in results] == [True, True, True, False]
    assert [r.remaining for r in results] == [2, 1, 0, 0]


def test_retry_after_decreases_with_time(small_tiers, clock):
    lim = InMemoryRateLimiter(small_tiers, clock)
    for _ in range(3):
        lim.check("k", "anonymous")
    first = lim.check("k", "anonymous").retry_after
    clock.advance(30)
    assert (first, lim.check("k", "anonymous").retry_after) == (60, 30)


def test_sliding_window_frees_one_slot_at_a_time(clock):
    lim = InMemoryRateLimiter({"anonymous": TierPolicy(2, 10)}, clock)
    lim.check("k", "anonymous")
    clock.advance(6)
    lim.check("k", "anonymous")
    assert not lim.check("k", "anonymous").allowed
    clock.advance(5)
    assert lim.check("k", "anonymous").allowed
    assert not lim.check("k", "anonymous").allowed


def test_keys_are_independent(small_tiers, clock):
    lim = InMemoryRateLimiter(small_tiers, clock)
    for _ in range(3):
        lim.check("a", "anonymous")
    assert lim.check("b", "anonymous").allowed


def test_unknown_tier_uses_default(small_tiers, clock):
    assert InMemoryRateLimiter(small_tiers, clock).check("k", "weird").limit == 3


def test_reset(small_tiers, clock):
    lim = InMemoryRateLimiter(small_tiers, clock)
    for _ in range(3):
        lim.check("k", "anonymous")
    lim.reset()
    assert lim.check("k", "anonymous").allowed
