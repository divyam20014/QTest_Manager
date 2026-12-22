"""Keeps credentials that travel in a URL path out of the logs."""

import re

# `/users/invite/<id>.<secret>/accept`: the token is the credential for the invitation.
_INVITE_ACCEPT = re.compile(r"^(/api/v1/users/invite/)[^/]+(/accept)$")


def redact_path(path: str) -> str:
    return _INVITE_ACCEPT.sub(r"\1***\2", path)
