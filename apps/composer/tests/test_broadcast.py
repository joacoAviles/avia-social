import datetime as dt

import pytest
from django.utils import timezone

from apps.composer import broadcast
from apps.media_library.models import MediaAsset
from apps.social_accounts.models import SocialAccount


@pytest.fixture
def ws(db, organization):
    from apps.workspaces.models import Workspace

    return Workspace.objects.create(name="Broadcast WS", organization=organization)


def _acct(ws, platform, pid):
    return SocialAccount.objects.create(
        workspace=ws, platform=platform, account_platform_id=pid, account_name=pid, oauth_access_token="t"
    )


def _video(ws, org, w=1080, h=1920, duration=30):
    return MediaAsset.objects.create(
        organization=org,
        workspace=ws,
        file="media_library/v.mp4",
        filename="v.mp4",
        media_type="video",
        duration=duration,
        width=w,
        height=h,
    )


def test_format_per_platform():
    vertical = type("A", (), {"duration": 30, "width": 1080, "height": 1920})()
    wide_long = type("A", (), {"duration": 600, "width": 1920, "height": 1080})()
    assert broadcast.format_for("instagram", wide_long) == "reel"
    assert broadcast.format_for("youtube", vertical) == "short"
    assert broadcast.format_for("youtube", wide_long) == "video"
    assert broadcast.format_for("facebook", vertical) == "reel"
    assert broadcast.format_for("facebook", wide_long) == "video"
    assert broadcast.format_for("tiktok", wide_long) == "video"
    assert broadcast.format_for("bluesky", vertical) is None


def test_broadcast_creates_one_post_per_account_staggered(ws, organization):
    ig, fb, yt = _acct(ws, "instagram", "ig1"), _acct(ws, "facebook", "fb1"), _acct(ws, "youtube", "yt1")
    start = timezone.now() + dt.timedelta(hours=1)
    created = broadcast.broadcast_video(
        workspace=ws,
        author=None,
        asset=_video(ws, organization),
        accounts=[ig, fb, yt],
        start=start,
        caption="hola",
        stagger_minutes=10,
        also_story=True,
    )
    kinds = [(a.platform, k) for a, k, _ in created]
    assert kinds == [
        ("instagram", "reel"),
        ("instagram", "story"),
        ("facebook", "reel"),
        ("facebook", "story"),
        ("youtube", "short"),
    ]
    assert created[1][2] - created[0][2] == dt.timedelta(minutes=10)


def test_broadcast_rejects_photo(ws, organization):
    photo = MediaAsset.objects.create(
        organization=organization, workspace=ws, file="media_library/p.jpg", filename="p.jpg", media_type="image"
    )
    with pytest.raises(ValueError):
        broadcast.broadcast_video(
            workspace=ws, author=None, asset=photo, accounts=[], start=timezone.now() + dt.timedelta(hours=1)
        )


def test_limits_and_suffix_are_configurable(ws, organization):
    long_vertical = type("A", (), {"duration": 80, "width": 1080, "height": 1920})()
    assert broadcast.format_for("youtube", long_vertical) == "video"
    assert broadcast.format_for("youtube", long_vertical, short_max=120) == "short"
    ig = _acct(ws, "instagram", "ig9")
    created = broadcast.broadcast_video(
        workspace=ws,
        author=None,
        asset=_video(ws, organization),
        accounts=[ig],
        start=timezone.now() + dt.timedelta(hours=1),
        caption="hola",
        caption_suffix="#avia",
    )
    from apps.composer.models import Post

    assert created and Post.objects.get().caption == "hola\n\n#avia"
