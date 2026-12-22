"""An invitation token is a credential, so it must not appear in access logs."""

from app.core.log_safety import redact_path


def test_the_invite_token_is_replaced_in_the_logged_path() -> None:
    path = "/api/v1/users/invite/3f1c2a9e-0000-4000-8000-000000000000.s3cr3t/accept"
    assert redact_path(path) == "/api/v1/users/invite/***/accept"


def test_other_paths_are_unchanged() -> None:
    for path in ("/api/v1/users", "/api/v1/projects/abc/members", "/api/v1/users/invite"):
        assert redact_path(path) == path
