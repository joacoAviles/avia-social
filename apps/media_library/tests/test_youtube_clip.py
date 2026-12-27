import subprocess
from pathlib import Path

import pytest

from apps.media_library import youtube_clip as yc
from apps.media_library.models import MediaAsset, YoutubeClipJob


@pytest.fixture
def ws(db, organization):
    from apps.workspaces.models import Workspace

    return Workspace.objects.create(name="Clip WS", organization=organization)


def test_only_youtube_links_are_accepted():
    assert yc.is_youtube_url("https://www.youtube.com/watch?v=abc")
    assert yc.is_youtube_url("https://youtu.be/abc")
    assert not yc.is_youtube_url("https://evil.com/watch?v=abc")
    assert not yc.is_youtube_url("https://youtube.com.evil.com/x")
    assert not yc.is_youtube_url("file:///etc/passwd")


@pytest.mark.django_db
def test_non_youtube_job_fails_cleanly(ws):
    job = YoutubeClipJob.objects.create(workspace=ws, url="https://evil.com/x")
    yc.process_job(job)
    job.refresh_from_db()
    assert job.status == "failed" and "YouTube" in job.error


@pytest.mark.django_db
def test_download_failure_is_reported_not_raised(ws, monkeypatch):
    monkeypatch.setattr(
        yc, "_run", lambda cmd, timeout: subprocess.CompletedProcess(cmd, 1, "", "ERROR: Video unavailable")
    )
    job = YoutubeClipJob.objects.create(workspace=ws, url="https://youtu.be/abc")
    yc.process_job(job)
    job.refresh_from_db()
    assert job.status == "failed" and "unavailable" in job.error


@pytest.mark.django_db
def test_success_creates_video_asset(ws, monkeypatch, tmp_path):
    def fake_run(cmd, timeout):
        if "yt_dlp" in cmd:
            out = cmd[cmd.index("-o") + 1].replace("%(ext)s", "mp4")
            Path(out).write_bytes(b"raw")
        elif cmd[0] == "ffmpeg":
            Path(cmd[-1]).write_bytes(b"clip")
        else:  # ffprobe
            return subprocess.CompletedProcess(
                cmd, 0, '{"streams":[{"width":1080,"height":1920}],"format":{"duration":"45.0"}}', ""
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(yc, "_run", fake_run)
    job = YoutubeClipJob.objects.create(workspace=ws, url="https://youtu.be/abc", start_seconds=10, seconds=45)
    assert yc.run_cycle() == 1
    job.refresh_from_db()
    assert job.status == "done" and job.asset
    asset = MediaAsset.objects.get(pk=job.asset_id)
    assert (asset.media_type, asset.width, asset.height, round(asset.duration)) == ("video", 1080, 1920, 45)
