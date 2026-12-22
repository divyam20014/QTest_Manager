"""Unbounded text is cut off at the edge: a login password is hashed once per candidate
organisation, and a comment body is stored and emailed on a mention."""

import pytest
from pydantic import ValidationError

from app.schemas.auth import LoginRequest
from app.schemas.comment import CommentCreateRequest


def test_a_login_password_has_a_length_limit() -> None:
    LoginRequest(email="a@example.com", password="x" * 128)
    with pytest.raises(ValidationError):
        LoginRequest(email="a@example.com", password="x" * 129)


def test_a_comment_body_has_a_length_limit() -> None:
    CommentCreateRequest(body="x" * 20_000)
    with pytest.raises(ValidationError):
        CommentCreateRequest(body="x" * 20_001)


def test_a_new_password_cannot_be_longer_than_a_login_accepts() -> None:
    from app.schemas.user import PasswordResetRequest

    PasswordResetRequest(new_password="Aa1" + "x" * 125)
    with pytest.raises(ValidationError):
        PasswordResetRequest(new_password="Aa1" + "x" * 126)
