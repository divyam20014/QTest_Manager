"""Cluster-wide "only one worker runs this sweep" lock (Postgres advisory lock).

Every worker replica runs the periodic sweeps (SLA breaches, report schedules, reminders,
retention, the job reaper). Without a lock two replicas both pick up the same due work and
send it twice. ``sweep_lock(name)`` yields True for exactly one caller at a time and False
for the rest, who simply skip that round.

The lock is session-level and held on its own dedicated connection, because the sweeps
commit repeatedly and a transaction-level lock would be released by their first commit.
"""

import zlib
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import text

from app.core.db import engine


@contextmanager
def sweep_lock(name: str) -> Iterator[bool]:
    key = zlib.crc32(f"qtesthub-sweep:{name}".encode())
    with engine.connect() as conn:
        acquired = bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar())
        conn.commit()
        try:
            yield acquired
        finally:
            if acquired:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                conn.commit()
