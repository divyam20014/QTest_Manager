from collections.abc import Callable

from slowapi import Limiter
from starlette.requests import Request

from app.core.client_ip import resolve_client_ip
from app.core.config import get_settings
from app.core.rate_limit_storage import PostgresRateLimitStorage  # noqa: F401  (registers qthpg://)


def _rate_limit_key(request: Request) -> str:
    # Same resolution as the IP allowlist, so behind the shipped proxy each real
    # client gets its own bucket instead of everyone sharing the proxy's address.
    return resolve_client_ip(request) or "unknown"


def scaled(per_minute: int) -> Callable[[], str]:
    """Per-minute limit for the sign-in/MFA endpoints, scaled by
    ``AUTH_RATE_LIMIT_MULTIPLIER`` (default 1 = the documented limits).

    Only for dev/e2e stacks: a fast browser test run signs in more often than
    8-10 times a minute from one IP and would be throttled. The multiplier is
    read per request (slowapi accepts a callable), and
    ``validate_for_production`` refuses to boot with anything but 1, so a
    production deployment always enforces the real limits. Lockout after
    repeated wrong passwords/codes is separate and unaffected.
    """

    def _limit() -> str:
        return f"{per_minute * get_settings().auth_rate_limit_multiplier}/minute"

    return _limit


class _GeneralLimiter(Limiter):
    """The in-memory limiter, linked to ``auth_limiter`` so enabling, disabling or resetting
    it (as the tests do) applies to both."""

    _linked: tuple[Limiter, ...] = ()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value
        for other in self._linked:
            other.enabled = value

    def reset(self) -> None:
        super().reset()
        for other in self._linked:
            other.reset()


# GAP-16: POST /auth/login had no throttling at all, letting an attacker submit unlimited
# password guesses against a known (tenant_id, email) pair. Keyed by client IP.
#
# ADR-216: ``auth_limiter`` (use it on login, MFA, signup, password and lead-capture
# endpoints) counts in Postgres, so the limit holds across all workers and replicas; if
# the table is unreachable it logs and lets the request through (swallow_errors) rather
# than locking everyone out. ``limiter`` stays in memory for the general backstop and the
# per-route expensive-operation limits, which run on every request and must stay cheap.
auth_limiter = Limiter(
    key_func=_rate_limit_key,
    storage_uri="qthpg://",
    swallow_errors=True,
    default_limits=[],
)

limiter = _GeneralLimiter(
    key_func=_rate_limit_key,
    # Deployment-hardening pass: a general backstop across every route, independent of the
    # tighter per-route limits (login, MFA, CSV import, attachment upload, platform,
    # invite-accept), so a route nobody thought to limit is never completely unbounded.
    # Generous enough that normal use (and the Playwright suite) never comes close.
    default_limits=["300/minute"],
)
limiter._linked = (auth_limiter,)
