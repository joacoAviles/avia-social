import datetime as dt
import shutil
import subprocess

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.composer import autopilot
from apps.composer.models import Post
from apps.media_library.models import MediaAsset
from apps.social_accounts.models import SocialAccount

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture
def ws(db, organization):
    from apps.workspaces.models import Workspace

    return Workspace.objects.create(name="Pilot WS", organization=organization)


@pytest.fixture
def video_bytes(tmp_path):
    out = tmp_path / "t.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=540x960:rate=10:duration=3",
            "-pix_fmt", "yuv420p", str(out),
        ],
        capture_output=True,
        check=True,
    )  # fmt: skip
    return out.read_bytes()


def test_clean_title_and_template():
    assert autopilot.clean_title("mi_video-nuevo 2.mp4") == "Mi video nuevo 2"
    assert autopilot.render_caption("{title} 🚀", "Hola") == "Hola 🚀"


def test_add_title_draws_a_band(tmp_path):
    path = tmp_path / "c.jpg"
    Image.new("RGB", (540, 960), (200, 200, 200)).save(path)
    autopilot.add_title(path, "Un titulo bastante largo para probar el salto de linea")
    assert Image.open(path).getpixel((10, 950)) != (200, 200, 200)


@pytest.mark.django_db
def test_run_covers_orders_and_schedules(ws, video_bytes):
    yt = SocialAccount.objects.create(
        workspace=ws, platform="youtube", account_platform_id="y1", account_name="yt", oauth_access_token="t"
    )
    ig = SocialAccount.objects.create(
        workspace=ws, platform="instagram", account_platform_id="i1", account_name="ig", oauth_access_token="t"
    )
    uploads = [
        SimpleUploadedFile("b_segundo.mp4", video_bytes, content_type="video/mp4"),
        SimpleUploadedFile("a_primero.mp4", video_bytes, content_type="video/mp4"),
    ]
    plan, problems = autopilot.run(
        workspace=ws, author=None, uploads=uploads, accounts=[yt, ig],
        times=[dt.time(12, 0), dt.time(19, 0)], tz="America/Santiago", stagger_minutes=10,
        also_story=False, caption_template="{title}", caption_suffix="#avia", cover_title=True,
        reel_max=90, short_max=60,
    )  # fmt: skip
    assert not problems
    assert [p["title"] for p in plan] == ["A primero", "B segundo"]
    assert all(p["covered"] and p["posts"] == 2 for p in plan)
    assert plan[0]["when"] < plan[1]["when"]
    covers = MediaAsset.objects.filter(media_type="image", source="autopilot")
    assert covers.count() == 2
    yt_pp = Post.objects.filter(platform_posts__social_account=yt).first().platform_posts.get(social_account=yt)
    assert yt_pp.platform_extra["post_type"] == "short"
    assert yt_pp.platform_extra["thumbnail_asset_id"] in {str(c.id) for c in covers}
    assert Post.objects.filter(caption="A primero\n\n#avia").exists()


def test_title_font_has_spanish_accents():
    font = autopilot._font(60)
    # the bundled font must draw accents instead of the "missing glyph" box
    assert font.getmask("í").getbbox() != font.getmask("\ufffe").getbbox()
    assert "inter" in str(getattr(font, "path", "")).lower()
