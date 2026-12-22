"""One way to open the outgoing mail connection, so every sender checks the certificate."""

import smtplib
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any


@contextmanager
def open_smtp(settings: Any) -> Iterator[smtplib.SMTP]:
    """An SMTP connection ready to send: upgraded to TLS with the server's certificate and
    host name verified (when `smtp_use_tls`), and signed in (when a user name is set)."""
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
        if settings.smtp_use_tls:
            client.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            client.login(settings.smtp_username, settings.smtp_password)
        yield client
