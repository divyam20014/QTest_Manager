"""Mail is sent over a connection whose certificate is checked. A bare `starttls()` would
accept any certificate, so an attacker on the path could read sign-in codes and links."""

import ssl
from pathlib import Path
from types import SimpleNamespace

from app.core import smtp

APP = Path(__file__).resolve().parents[1] / "app"


def _settings(**overrides):
    values = dict(
        smtp_host="smtp.example.com",
        smtp_port=587,
        smtp_use_tls=True,
        smtp_username="mailer",
        smtp_password="secret",
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class _FakeSMTP:
    instances: list["_FakeSMTP"] = []

    def __init__(self, host, port, timeout=None):
        self.calls: list[tuple] = []
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, **kwargs):
        self.calls.append(("starttls", kwargs))

    def login(self, username, password):
        self.calls.append(("login", username))


def test_the_connection_verifies_the_server_certificate_and_name(monkeypatch) -> None:
    _FakeSMTP.instances.clear()
    monkeypatch.setattr(smtp.smtplib, "SMTP", _FakeSMTP)

    with smtp.open_smtp(_settings()):
        pass

    (client,) = _FakeSMTP.instances
    assert [name for name, _ in client.calls] == ["starttls", "login"]
    context = client.calls[0][1]["context"]
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_no_tls_and_no_login_when_neither_is_configured(monkeypatch) -> None:
    _FakeSMTP.instances.clear()
    monkeypatch.setattr(smtp.smtplib, "SMTP", _FakeSMTP)

    with smtp.open_smtp(_settings(smtp_use_tls=False, smtp_username="")):
        pass

    assert _FakeSMTP.instances[0].calls == []


def test_no_sender_starts_tls_without_a_verifying_context() -> None:
    offenders = [
        str(path.relative_to(APP))
        for path in APP.rglob("*.py")
        if "starttls()" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
