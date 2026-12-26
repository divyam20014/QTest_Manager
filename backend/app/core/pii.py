"""PII masking for API responses: email addresses and mobile numbers.

Masked by default for everyone. Shown in full only to (a) the user the record is about, and
(b) people who manage users: the Admin role or the `user.manage` permission. The masking is applied
to the JSON a route returns (see `PiiMaskingMiddleware` in app.main), keyed on field names, so a
new schema with an `email` or `phone` field is covered without touching its route.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

_EMAIL_KEY = re.compile(r"(^|_)emails?$", re.IGNORECASE)
_PHONE_KEY = re.compile(r"(^|_)(phone|mobile|msisdn|telephone|cell)(_?(number|no))?s?$", re.I)
# A person's own record has one of these keys holding their user id.
_OWNER_KEYS = ("id", "user_id")
_REVEAL_PERMISSION = "user.manage"


@dataclass(frozen=True)
class Viewer:
    user_id: UUID
    reveal: bool  # may see everyone's contact details
    tenant_id: UUID | None = None


def viewer_for(
    user_id: UUID, tenant_id: UUID, org_role_code: str, org_permissions: set[str]
) -> Viewer:
    reveal = org_role_code == "admin" or _REVEAL_PERMISSION in org_permissions
    return Viewer(user_id, reveal, tenant_id)


def mask_email(value: str) -> str:
    """`alice.smith@example.com` -> `a***@example.com`. Never raises on odd input."""
    local, at, domain = value.partition("@")
    if not at or not local:
        return "***"
    return f"{local[0]}***@{domain}"


def audit_email_fields(email: str) -> dict[str, str]:
    """What an audit event may say about an address (C11).

    The audit log is append-only and hash-chained, so a row cannot be edited when its subject is
    later erased. Rows therefore never get the address itself: `email_masked` is for a person
    reading the trail, `email_ref` is a keyed hash (HMAC-SHA-256, first 16 bytes as hex) so an
    auditor can still tell that two events concern the same address. Without the server's key
    the reference cannot be turned back into, or checked against, an address.
    """
    from app.core.config import get_settings

    key = get_settings().audit_checkpoint_hmac_key.encode()
    normalised = email.strip().lower()
    ref = hmac.new(key, b"audit-email-ref:" + normalised.encode(), hashlib.sha256).hexdigest()[:32]
    return {"email_masked": mask_email(normalised), "email_ref": ref}


def mask_phone(value: str) -> str:
    """Keeps the last two digits and a leading `+`: `+91 98765 43210` -> `+**********10`."""
    digits = [c for c in value if c.isdigit()]
    if len(digits) <= 2:
        return "*" * max(len(digits), 3)
    plus = "+" if value.strip().startswith("+") else ""
    return f"{plus}{'*' * (len(digits) - 2)}{''.join(digits[-2:])}"


def _mask_value(key: str, value: Any) -> Any:
    if isinstance(value, str):
        if _EMAIL_KEY.search(key):
            return mask_email(value)
        if _PHONE_KEY.search(key):
            return mask_phone(value)
    elif isinstance(value, list) and _EMAIL_KEY.search(key):
        return [mask_email(v) if isinstance(v, str) else v for v in value]
    return value


def mask_pii(data: Any, viewer: Viewer) -> Any:
    """A copy of `data` with contact details masked (the original is not changed)."""
    if viewer.reveal:
        return data
    return _walk(data, str(viewer.user_id))


def _walk(node: Any, me: str) -> Any:
    if isinstance(node, list):
        return [_walk(item, me) for item in node]
    if not isinstance(node, dict):
        return node
    own = any(str(node.get(k)) == me for k in _OWNER_KEYS if k in node)
    out: dict[str, Any] = {}
    for key, value in node.items():
        if isinstance(value, dict):
            out[key] = _walk(value, me)
        elif isinstance(value, list) and not (_EMAIL_KEY.search(key) and not own):
            out[key] = _walk(value, me)
        else:
            out[key] = value if own else _mask_value(key, value)
    return out


# A cheap check on the raw body, so a reveal is only parsed when it could hold contact details.
PII_HINT = re.compile(rb'"[A-Za-z_]*(email|phone|mobile|msisdn|telephone)[A-Za-z_]*"', re.I)


def count_foreign_pii(data: Any, viewer: Viewer) -> int:
    """How many email/phone values in `data` belong to someone other than the viewer (what a
    user manager is shown unmasked)."""
    me = str(viewer.user_id)

    def walk(node: Any) -> int:
        if isinstance(node, list):
            return sum(walk(item) for item in node)
        if not isinstance(node, dict):
            return 0
        own = any(str(node.get(k)) == me for k in _OWNER_KEYS if k in node)
        total = 0
        for key, value in node.items():
            if isinstance(value, dict | list) and not (
                isinstance(value, list) and _EMAIL_KEY.search(key)
            ):
                total += walk(value)
            elif not own and isinstance(value, str | list) and _mask_value(key, value) != value:
                total += len(value) if isinstance(value, list) else 1
        return total

    return walk(data)
