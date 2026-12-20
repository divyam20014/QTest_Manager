"""Security hardening: client-IP resolution, job-status scoping, download header."""

from types import SimpleNamespace

import pytest

from app.api.attachments import _content_disposition
from app.core import client_ip as client_ip_mod
from app.core.config import get_settings


def _req(xff: str | None, peer: str = "172.18.0.5"):
    headers = {"x-forwarded-for": xff} if xff is not None else {}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=peer))


@pytest.fixture
def cfg(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "trust_proxy_headers", True)
    monkeypatch.setattr(s, "trusted_proxy_count", 1)
    return s


def test_untrusted_proxy_uses_peer(monkeypatch):
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", False)
    assert client_ip_mod.resolve_client_ip(_req("1.2.3.4")) == "172.18.0.5"


def test_spoofed_left_entry_is_ignored(cfg):
    # attacker sends XFF: 10.0.0.1 ; our single proxy appends the real peer
    assert client_ip_mod.resolve_client_ip(_req("10.0.0.1, 203.0.113.9")) == "203.0.113.9"


def test_two_proxy_chain(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "trusted_proxy_count", 2)
    # edge overwrote with the real client, web appended the edge's address
    assert client_ip_mod.resolve_client_ip(_req("203.0.113.9, 172.18.0.3")) == "203.0.113.9"


def test_short_header_and_missing_header_fall_back(cfg, monkeypatch):
    monkeypatch.setattr(cfg, "trusted_proxy_count", 3)
    assert client_ip_mod.resolve_client_ip(_req("203.0.113.9")) == "203.0.113.9"
    assert client_ip_mod.resolve_client_ip(_req(None)) == "172.18.0.5"


def test_content_disposition_neutralises_hostile_names():
    header = _content_disposition('evil"; x=y\r\nSet-Cookie: a=b.pdf')
    assert "\r" not in header and "\n" not in header
    assert header.count('"') == 2
    assert "filename*=UTF-8''" in header
    assert _content_disposition("rapport-é.pdf").startswith('attachment; filename="rapport-_.pdf"')
