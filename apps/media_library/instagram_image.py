"""Instagram-safe renditions of an uploaded photo.

Instagram feed photos must be JPEG with an aspect ratio between 4:5 (0.8) and
1.91:1. Anything else is refused by Meta with error 36003 / 2207009 ("The aspect
ratio is not supported"), including PNG and WebP uploads, whose ratio Meta then
reports as blank. Rather than make the user re-export every image, the publisher
points Instagram at a signed URL on this app that serves a corrected copy; the
stored original is never touched.
"""

from __future__ import annotations

import io

from django.core import signing
from PIL import Image, ImageOps

SALT = "avia.instagram-image"
MIN_RATIO = 0.8  # 4:5 portrait
MAX_RATIO = 1.91  # landscape
MAX_SIDE = 1440
# Signed links outlive a publish retry window but not forever.
MAX_AGE_SECONDS = 3 * 24 * 3600


def sign_asset(asset_id) -> str:
    return signing.dumps(str(asset_id), salt=SALT)


def unsign_asset(token: str) -> str:
    return signing.loads(token, salt=SALT, max_age=MAX_AGE_SECONDS)


def target_size(width: int, height: int) -> tuple[int, int]:
    """Smallest canvas around the photo whose ratio Instagram accepts."""
    ratio = width / height
    if ratio < MIN_RATIO:
        return round(height * MIN_RATIO), height
    if ratio > MAX_RATIO:
        return width, round(width / MAX_RATIO)
    return width, height


def needs_fixing(width: int, height: int, fmt: str | None) -> bool:
    ratio = width / height
    return fmt != "JPEG" or not (MIN_RATIO <= ratio <= MAX_RATIO)


def to_instagram_jpeg(source) -> bytes:
    """Return JPEG bytes padded (never cropped) to an accepted aspect ratio."""
    img = Image.open(source)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.split()[3])
        img = flat
    else:
        img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    width, height = img.size
    canvas_w, canvas_h = target_size(width, height)
    if (canvas_w, canvas_h) != (width, height):
        canvas = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
        canvas.paste(img, ((canvas_w - width) // 2, (canvas_h - height) // 2))
        img = canvas
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92, optimize=True)
    return out.getvalue()


STORY_SIZE = (1080, 1920)


def to_story_jpeg(source) -> bytes:
    """JPEG at 9:16 for Stories: the photo centred over a blurred copy of itself.

    Nothing is cropped out of the photo, and no white bars frame it.
    """
    from PIL import ImageFilter

    img = Image.open(source)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.split()[3])
        img = flat
    else:
        img = img.convert("RGB")
    canvas = ImageOps.fit(img, STORY_SIZE, method=Image.BILINEAR).filter(ImageFilter.GaussianBlur(40))
    fitted = ImageOps.contain(img, STORY_SIZE)
    canvas.paste(fitted, ((STORY_SIZE[0] - fitted.width) // 2, (STORY_SIZE[1] - fitted.height) // 2))
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=90)
    return out.getvalue()
