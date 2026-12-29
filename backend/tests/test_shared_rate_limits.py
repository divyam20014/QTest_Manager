"""ADR-216: the sign-in rate limits are counted in Postgres, not per process."""

import time

from limits import parse
from limits.strategies import FixedWindowRateLimiter

from app.core.rate_limit import auth_limiter
from app.core.rate_limit_storage import PostgresRateLimitStorage


def _fresh_storage() -> PostgresRateLimitStorage:
    return PostgresRateLimitStorage("qthpg://")


def test_two_workers_share_one_count() -> None:
    # Two independent storage objects stand in for two uvicorn workers.
    worker_a, worker_b = _fresh_storage(), _fresh_storage()
    worker_a.reset()
    key = "test/shared-count"
    item = parse("3/minute")
    strategy_a = FixedWindowRateLimiter(worker_a)
    strategy_b = FixedWindowRateLimiter(worker_b)
    assert strategy_a.hit(item, key)
    assert strategy_b.hit(item, key)
    assert strategy_a.hit(item, key)
    # The 4th hit is refused no matter which worker receives it.
    assert not strategy_b.hit(item, key)
    assert not strategy_a.hit(item, key)
    worker_a.reset()


def test_window_expires_and_clear_resets_a_key() -> None:
    storage = _fresh_storage()
    storage.reset()
    # A 2-second window: wide enough that a slow, busy machine still makes both hits inside it.
    assert storage.incr("test/expiry", 2) == 1
    assert storage.incr("test/expiry", 2) == 2
    assert storage.get("test/expiry") == 2
    time.sleep(2.2)
    assert storage.get("test/expiry") == 0
    assert storage.incr("test/expiry", 60) == 1  # a new window starts at 1
    storage.clear("test/expiry")
    assert storage.get("test/expiry") == 0
    storage.reset()


def test_auth_limiter_uses_the_postgres_storage_and_is_linked() -> None:
    from app.core.rate_limit import limiter

    assert isinstance(auth_limiter._storage, PostgresRateLimitStorage)
    previous = limiter.enabled
    try:
        limiter.enabled = True
        assert auth_limiter.enabled is True
        limiter.enabled = False
        assert auth_limiter.enabled is False
    finally:
        limiter.enabled = previous
