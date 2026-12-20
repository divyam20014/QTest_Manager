"""ADR-216: Postgres-backed storage for the sign-in rate limits.

slowapi's default storage is per-process memory, so with N uvicorn workers (or replicas) a
limit of 10/minute really allowed 10 x N. This storage keeps the fixed-window counters in
the ``rate_limit_counters`` table instead, so every worker sees the same count. It is used
only for the sensitive endpoints (login, MFA, signup, password, lead capture); the general
300/minute backstop stays in memory because it runs on every request and must stay cheap.

Each call is one short statement in its own transaction on the application engine; the
table has no row-level security (a key is a client address and route, not tenant data).
"""

import random

from limits.storage import Storage
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.db import engine

_INCR = text(
    """
    INSERT INTO rate_limit_counters (key, count, expires_at)
    VALUES (:k, :amount, now() + make_interval(secs => :expiry))
    ON CONFLICT (key) DO UPDATE SET
        count = CASE WHEN rate_limit_counters.expires_at <= now()
                     THEN :amount ELSE rate_limit_counters.count + :amount END,
        expires_at = CASE WHEN rate_limit_counters.expires_at <= now()
                          THEN now() + make_interval(secs => :expiry)
                          ELSE rate_limit_counters.expires_at END
    RETURNING count
    """
)


class PostgresRateLimitStorage(Storage):
    STORAGE_SCHEME = ["qthpg"]

    def __init__(self, uri: str | None = None, wrap_exceptions: bool = False, **options) -> None:
        super().__init__(uri, wrap_exceptions=wrap_exceptions, **options)

    @property
    def base_exceptions(self) -> type[Exception] | tuple[type[Exception], ...]:
        return SQLAlchemyError

    def incr(self, key: str, expiry: int, amount: int = 1) -> int:
        with engine.begin() as conn:
            count = conn.execute(_INCR, {"k": key, "amount": amount, "expiry": expiry}).scalar_one()
            if random.random() < 0.01:  # opportunistic cleanup of long-expired windows
                conn.execute(
                    text(
                        "DELETE FROM rate_limit_counters "
                        "WHERE expires_at < now() - interval '1 hour'"
                    )
                )
        return int(count)

    def get(self, key: str) -> int:
        with engine.connect() as conn:
            value = conn.execute(
                text("SELECT count FROM rate_limit_counters WHERE key = :k AND expires_at > now()"),
                {"k": key},
            ).scalar_one_or_none()
        return int(value or 0)

    def get_expiry(self, key: str) -> float:
        import time

        with engine.connect() as conn:
            value = conn.execute(
                text(
                    "SELECT extract(epoch FROM expires_at - now()) "
                    "FROM rate_limit_counters WHERE key = :k"
                ),
                {"k": key},
            ).scalar_one_or_none()
        return time.time() + float(value or 0)

    def check(self) -> bool:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM rate_limit_counters LIMIT 1"))
            return True
        except SQLAlchemyError:
            return False

    def reset(self) -> int | None:
        with engine.begin() as conn:
            return conn.execute(text("DELETE FROM rate_limit_counters")).rowcount

    def clear(self, key: str) -> None:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM rate_limit_counters WHERE key = :k"), {"k": key})
