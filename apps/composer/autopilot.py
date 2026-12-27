"""Piloto automático: drop in finished videos, get them covered, titled,
ordered and scheduled.

For each video (in file-name order) the app

* reads its size and length,
* picks a representative frame as the cover (optionally with the title on it),
* turns the file name into a title and the workspace template into the text,
* assigns the next free publishing slot, and
* schedules it on every chosen account in the format that fits each network
  (see ``broadcast``).

Custom covers are uploaded where the network API allows it (YouTube). Instagram,
Facebook and TikTok choose their own cover from the video.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import re
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.files import File
from PIL import Image, ImageDraw, ImageFont

from apps.media_library.models import MediaAsset
from apps.media_library.youtube_clip import _probe

from . import broadcast, stories

COVER_WIDTH = 1080


def clean_title(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[_\-.]+", " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip()
    return (stem[:1].upper() + stem[1:]) if stem else "Video"


def render_caption(template: str, title: str) -> str:
    return (template or "{title}").replace("{title}", title).strip()


def extract_cover(video: Path, out: Path, duration: float) -> bool:
    """Save a representative frame (about 30 % in) as a JPEG."""
    seek = max(0.0, min(duration * 0.3, max(duration - 1, 0)))
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{seek:.2f}",
        "-i",
        str(video),
        "-vf",
        f"thumbnail=90,scale='min({COVER_WIDTH},iw)':-2",
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(out),
    ]
    try:
        subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired:
        return False
    return out.exists() and out.stat().st_size > 0


def _font(size: int):
    """Inter ships with the app and has the accents Spanish titles need."""
    path = Path(settings.BASE_DIR) / "static" / "fonts" / "inter.ttf"
    try:
        font = ImageFont.truetype(str(path), size)
        with contextlib.suppress(OSError, AttributeError, ValueError):
            font.set_variation_by_name("Bold")
        return font
    except OSError:
        return ImageFont.load_default(size=size)


def add_title(path: Path, title: str) -> None:
    """Draw ``title`` on a dark band along the bottom of the cover."""
    image = Image.open(path).convert("RGB")
    width, height = image.size
    size = max(28, width // 14)
    font = _font(size)
    draw = ImageDraw.Draw(image, "RGBA")
    words, lines, line = title.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width * 0.88 or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    lines.append(line)
    lines = lines[:3]
    band = int(size * 1.25 * len(lines) + size)
    draw.rectangle([0, height - band, width, height], fill=(0, 0, 0, 170))
    y = height - band + size // 2
    for text in lines:
        draw.text((width * 0.06, y), text, font=font, fill=(255, 255, 255, 255))
        y += int(size * 1.25)
    image.save(path, "JPEG", quality=88)


def _store_video(upload, workspace, author, tmpdir: Path) -> tuple[MediaAsset, Path]:
    source = tmpdir / "source.mp4"
    with source.open("wb") as handle:
        for chunk in upload.chunks():
            handle.write(chunk)
    meta = _probe(source)
    with source.open("rb") as handle:
        asset = MediaAsset(
            organization=workspace.organization,
            workspace=workspace,
            uploaded_by=author,
            filename=upload.name,
            media_type=MediaAsset.MediaType.VIDEO,
            mime_type=upload.content_type or "video/mp4",
            file_size=source.stat().st_size,
            source="autopilot",
            width=meta["width"],
            height=meta["height"],
            duration=meta["duration"],
        )
        asset.file.save(upload.name, File(handle), save=True)
    return asset, source


def _store_cover(asset: MediaAsset, source: Path, title: str, overlay: bool, tmpdir: Path) -> MediaAsset | None:
    cover = tmpdir / "cover.jpg"
    if not extract_cover(source, cover, asset.duration or 0):
        return None
    if overlay:
        add_title(cover, title)
    with cover.open("rb") as handle:
        image = MediaAsset(
            organization=asset.organization,
            workspace=asset.workspace,
            uploaded_by=asset.uploaded_by,
            filename=f"portada-{asset.id.hex[:8]}.jpg",
            media_type=MediaAsset.MediaType.IMAGE,
            mime_type="image/jpeg",
            file_size=cover.stat().st_size,
            source="autopilot",
        )
        image.file.save(image.filename, File(handle), save=True)
    return image


def run(
    *,
    workspace,
    author,
    uploads: list,
    accounts: list,
    times: list[dt.time],
    tz: str,
    stagger_minutes: int,
    also_story: bool,
    caption_template: str,
    caption_suffix: str,
    cover_title: bool,
    reel_max: int,
    short_max: int,
):
    """Process every upload. Returns ``(plan, problems)``.

    ``plan`` is a list of dicts: title, when, covered, posts (count).
    """
    uploads = sorted(uploads, key=lambda f: f.name.lower())
    when = stories.slots(times, len(uploads), tz=tz)
    plan, problems = [], []
    for upload, slot in zip(uploads, when, strict=False):
        title = clean_title(upload.name)
        try:
            with tempfile.TemporaryDirectory(prefix="autopilot-") as tmp:
                tmpdir = Path(tmp)
                asset, source = _store_video(upload, workspace, author, tmpdir)
                cover = _store_cover(asset, source, title, cover_title, tmpdir)
            created = broadcast.broadcast_video(
                workspace=workspace,
                author=author,
                asset=asset,
                accounts=accounts,
                start=slot,
                caption=render_caption(caption_template, title),
                title=title,
                stagger_minutes=stagger_minutes,
                also_story=also_story,
                caption_suffix=caption_suffix,
                reel_max=reel_max,
                short_max=short_max,
                cover_asset=cover,
            )
        except Exception as exc:
            problems.append((upload.name, str(exc)[:200]))
            continue
        plan.append({"title": title, "when": slot, "covered": cover is not None, "posts": len(created)})
    if len(uploads) > len(when):
        problems.append(("", "Algunos videos no entraron en la tanda."))
    return plan, problems
