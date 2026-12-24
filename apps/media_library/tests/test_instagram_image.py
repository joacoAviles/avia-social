import io

import pytest
from django.core import signing
from PIL import Image

from apps.media_library import instagram_image as ig


def _png(w, h, mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (w, h), (10, 120, 200) if mode == "RGB" else (10, 120, 200, 128)).save(buf, "PNG")
    buf.seek(0)
    return buf


def _open(data):
    return Image.open(io.BytesIO(data))


@pytest.mark.parametrize(
    "w,h,expected",
    [(1000, 1000, (1000, 1000)), (1080, 1920, (1536, 1920)), (3000, 1000, (3000, 1571)), (1080, 1350, (1080, 1350))],
)
def test_target_size_lands_inside_instagram_range(w, h, expected):
    cw, ch = ig.target_size(w, h)
    assert (cw, ch) == expected
    assert ig.MIN_RATIO - 0.01 <= cw / ch <= ig.MAX_RATIO + 0.01


def test_png_becomes_jpeg_with_valid_ratio_and_is_padded_not_cropped():
    out = _open(ig.to_instagram_jpeg(_png(1080, 1920)))
    assert out.format == "JPEG"
    assert 0.79 <= out.width / out.height <= 1.92
    assert out.height <= ig.MAX_SIDE


def test_transparent_png_is_flattened():
    out = _open(ig.to_instagram_jpeg(_png(800, 800, "RGBA")))
    assert out.mode == "RGB"


def test_wide_banner_gets_height_added():
    out = _open(ig.to_instagram_jpeg(_png(2400, 400)))
    assert out.width / out.height <= ig.MAX_RATIO + 0.01


def test_token_roundtrip_and_tamper():
    token = ig.sign_asset("abc-123")
    assert ig.unsign_asset(token) == "abc-123"
    with pytest.raises(signing.BadSignature):
        ig.unsign_asset(token + "x")


@pytest.mark.django_db
def test_endpoint_rejects_bad_token(client):
    assert client.get("/media/ig/not-a-token.jpg").status_code == 404
