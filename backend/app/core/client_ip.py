"""Single source of truth for "which IP is calling", shared by the IP allowlist,
audit logging and the rate limiter (they must agree, otherwise one of them can
be bypassed or all users end up sharing the proxy's address)."""

from starlette.requests import Request

from app.core.config import get_settings


def resolve_client_ip(request: Request) -> str | None:
    """The caller's IP.

    ``X-Forwarded-For`` is honoured only when ``trust_proxy_headers`` is on, and
    then only the entry our own proxies appended -- counted from the *right* by
    ``trusted_proxy_count`` -- never the client-controlled left-hand entries
    (``X-Forwarded-For: <allowlisted ip>`` sent by an attacker lands on the left).
    """
    settings = get_settings()
    peer = request.client.host if request.client else None
    if not settings.trust_proxy_headers:
        return peer
    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded:
        return peer
    hops = [h.strip() for h in forwarded.split(",") if h.strip()]
    if not hops:
        return peer
    count = max(1, settings.trusted_proxy_count)
    # Fewer entries than trusted proxies: the header did not pass through all of
    # them, so fall back to the earliest entry rather than indexing out of range.
    return hops[-count] if len(hops) >= count else hops[0]
