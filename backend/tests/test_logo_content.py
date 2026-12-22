"""The brand logo must really be the image type it claims, and an SVG must carry no
script or outside references (it is shown to every signed-in user)."""

import pytest

from app.core.errors import ValidationAppError
from app.services.settings_service import check_logo_content

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 20
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"0" * 20
SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    b'<rect width="10" height="10"/></svg>'
)


@pytest.mark.parametrize(
    ("mime", "data"),
    [("image/png", PNG), ("image/jpeg", JPEG), ("image/webp", WEBP), ("image/svg+xml", SVG)],
)
def test_a_genuine_image_is_accepted(mime: str, data: bytes) -> None:
    check_logo_content(data, mime)


@pytest.mark.parametrize(
    ("mime", "data"),
    [("image/png", b"<html>not a png</html>"), ("image/jpeg", PNG), ("image/webp", SVG)],
)
def test_bytes_that_do_not_match_the_type_are_rejected(mime: str, data: bytes) -> None:
    with pytest.raises(ValidationAppError):
        check_logo_content(data, mime)


@pytest.mark.parametrize(
    "svg",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div/></foreignObject></svg>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><a href="javascript:alert(1)"/></svg>',
        b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg"/>',
        b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://evil.example/x.png"/></svg>',
    ],
)
def test_an_svg_with_active_or_external_content_is_rejected(svg: bytes) -> None:
    with pytest.raises(ValidationAppError):
        check_logo_content(svg, "image/svg+xml")
