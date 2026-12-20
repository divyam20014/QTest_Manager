"""Send emails after the database transaction commits, never inside it.

``queue_email(db, fn, *args)`` remembers the call on the session and runs it only once
that session commits. Consequences, all deliberate:

* a slow or failing mail server cannot hold a request thread or a transaction open;
* a rolled-back action sends no email (previously the email left before the commit);
* a delivery error is logged and never aborts the business action that triggered it.

With ``EMAIL_ASYNC`` (the default) delivery runs on a small thread pool; with it off it
runs inline right after the commit.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import logger

_INFO_KEY = "email_outbox"
_executor: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="email-outbox")
    return _executor


def _run(fn: Callable[..., Any], args: tuple[Any, ...]) -> None:
    try:
        fn(*args)
    except Exception:  # noqa: BLE001 -- delivery must never break the caller
        logger.exception("email delivery failed")


def queue_email(db: Session, fn: Callable[..., Any], *args: Any) -> None:
    db.info.setdefault(_INFO_KEY, []).append((fn, args))


@event.listens_for(Session, "after_commit")
def _flush_outbox(session: Session) -> None:
    pending = session.info.pop(_INFO_KEY, None)
    if not pending:
        return
    use_pool = get_settings().email_async
    for fn, args in pending:
        if use_pool:
            _pool().submit(_run, fn, args)
        else:
            _run(fn, args)


@event.listens_for(Session, "after_soft_rollback")
def _drop_outbox(session: Session, previous_transaction: Any) -> None:
    # Fires on every rollback() call, including one on a session that never started a
    # database transaction. Only the outermost rollback discards the queue: a savepoint
    # rollback leaves the surrounding transaction, and what it queued, intact.
    if previous_transaction.parent is None:
        session.info.pop(_INFO_KEY, None)
