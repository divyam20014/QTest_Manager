"""CSRF defence in depth for the cookie-authenticated planes.

The session cookies are SameSite (Lax for tenants, Strict for the platform
console), but SameSite does not stop a request from a sibling subdomain or via
cookie-tossing. A browser always sends ``Origin`` on a cross-origin
state-changing request, so rejecting an ``Origin`` that is not one of our own
closes that gap. Non-browser clients (curl, CI, scripts) send no ``Origin`` and
are unaffected -- they are not a CSRF vector, because they do not hold a
victim's browser cookie.
"""

from starlette.requests import Request

from app.core.config import get_settings
from app.core.errors import ForbiddenError

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def enforce_same_origin(request: Request) -> None:
    if request.method in _SAFE_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is not None and origin not in get_settings().cors_allow_origins:
        raise ForbiddenError("Cross-origin request rejected")
