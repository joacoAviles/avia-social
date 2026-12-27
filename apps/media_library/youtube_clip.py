"""Cut a short clip out of a YouTube video and store it in the media library.

Runs in the worker (``run_youtube_clip_cycle``), never in a web request:
yt-dlp downloads only the requested section, ffmpeg re-encodes it (optionally
cropped to 9:16) and the result becomes an ordinary video ``MediaAsset``.
Only youtube.com / youtu.be links are accepted.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from django.core.files import File

from .models import MediaAsset, YoutubeClipJob

logger = logging.getLogger(__name__)

DOWNLOAD_TIMEOUT = 600
ENCODE_TIMEOUT = 300
MAX_CLIP_SECONDS = 180
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}


class ClipError(Exception):
    pass


def is_youtube_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme in ("http", "https") and (parsed.hostname or "").lower() in YOUTUBE_HOSTS


def _run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ClipError("Se agotó el tiempo procesando el video.") from exc


def _probe(path: Path) -> dict:
    out = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        60,
    )
    try:
        data = json.loads(out.stdout or "{}")
        stream = (data.get("streams") or [{}])[0]
        return {
            "width": int(stream.get("width") or 0),
            "height": int(stream.get("height") or 0),
            "duration": float((data.get("format") or {}).get("duration") or 0),
        }
    except (ValueError, TypeError, IndexError):
        return {"width": 0, "height": 0, "duration": 0.0}


def make_clip(job: YoutubeClipJob) -> MediaAsset:
    if not is_youtube_url(job.url):
        raise ClipError("Solo se aceptan enlaces de YouTube.")
    seconds = max(1, min(job.seconds, MAX_CLIP_SECONDS))
    start, end = job.start_seconds, job.start_seconds + seconds
    with tempfile.TemporaryDirectory(prefix="ytclip-") as tmp:
        tmpdir = Path(tmp)
        raw = tmpdir / "raw.%(ext)s"
        dl = _run(
            [
                sys.executable,
                "-m",
                "yt_dlp",
                "--no-playlist",
                "--no-warnings",
                "-f",
                "bv*[height<=1080]+ba/b[height<=1080]/b",
                "--download-sections",
                f"*{start}-{end}",
                "--force-keyframes-at-cuts",
                "--merge-output-format",
                "mp4",
                "-o",
                str(raw),
                job.url,
            ],
            DOWNLOAD_TIMEOUT,
        )
        files = list(tmpdir.glob("raw.*"))
        if dl.returncode != 0 or not files:
            reason = (dl.stderr or "").strip().splitlines()[-1:] or ["YouTube no entregó el video."]
            raise ClipError(f"No se pudo descargar: {reason[0][:300]}")
        out = tmpdir / "clip.mp4"
        vf = ["-vf", "crop=ih*9/16:ih,scale=1080:1920,setsar=1"] if job.vertical else []
        enc = _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(files[0]),
                *vf,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(out),
            ],
            ENCODE_TIMEOUT,
        )
        if enc.returncode != 0 or not out.exists():
            raise ClipError("No se pudo convertir el video.")
        meta = _probe(out)
        with out.open("rb") as handle:
            asset = MediaAsset(
                organization=job.workspace.organization,
                workspace=job.workspace,
                uploaded_by=job.requested_by,
                filename=f"youtube-{job.id.hex[:8]}.mp4",
                media_type=MediaAsset.MediaType.VIDEO,
                mime_type="video/mp4",
                file_size=out.stat().st_size,
                source="youtube",
                width=meta["width"],
                height=meta["height"],
                duration=meta["duration"],
            )
            asset.file.save(f"youtube-{job.id.hex[:8]}.mp4", File(handle), save=True)
    return asset


def process_job(job: YoutubeClipJob) -> None:
    job.status = YoutubeClipJob.Status.RUNNING
    job.save(update_fields=["status"])
    try:
        asset = make_clip(job)
    except ClipError as exc:
        job.status, job.error = YoutubeClipJob.Status.FAILED, str(exc)
    except Exception as exc:  # never leave a job stuck in "running"
        logger.exception("youtube clip job %s crashed", job.pk)
        job.status, job.error = YoutubeClipJob.Status.FAILED, f"Error inesperado: {exc}"[:500]
    else:
        job.status, job.asset, job.error = YoutubeClipJob.Status.DONE, asset, ""
    job.save(update_fields=["status", "asset", "error"])


def run_cycle(limit: int = 2) -> int:
    """Process queued jobs, oldest first. Returns how many were handled."""
    jobs = list(YoutubeClipJob.objects.filter(status=YoutubeClipJob.Status.QUEUED).order_by("created_at")[:limit])
    for job in jobs:
        process_job(job)
    return len(jobs)
