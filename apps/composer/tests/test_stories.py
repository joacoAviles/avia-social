import datetime as dt

import pytest
from django.utils import timezone

from apps.composer import stories
from apps.media_library.models import MediaAsset
from apps.social_accounts.models import SocialAccount


@pytest.fixture
def ws(db, organization):
    from apps.workspaces.models import Workspace

    return Workspace.objects.create(name="Stories WS", organization=organization)


@pytest.fixture
def fb(db, ws):
    return SocialAccount.objects.create(
        workspace=ws, platform="facebook", account_platform_id="p", account_name="Page", oauth_access_token="t"
    )


def _asset(ws, org, name, kind="image", duration=0, w=1080, h=1920):
    return MediaAsset.objects.create(
        organization=org,
        workspace=ws,
        file=f"media_library/{name}",
        filename=name,
        media_type=kind,
        duration=duration,
        width=w,
        height=h,
    )


def test_parse_times_falls_back_to_defaults():
    assert stories.parse_times("") == [dt.time(9, 30), dt.time(13, 30), dt.time(19, 30)]
    assert stories.parse_times("20:00, 08:15, x") == [dt.time(8, 15), dt.time(20, 0)]


def test_slots_are_in_the_future_and_ordered():
    now = dt.datetime(2026, 12, 26, 14, 0, tzinfo=dt.UTC)  # 11:00 in Santiago
    got = stories.slots([dt.time(9, 30), dt.time(13, 30)], 3, tz="America/Santiago", now=now)
    assert [g.strftime("%d %H:%M") for g in got] == ["26 13:30", "27 09:30", "27 13:30"]


@pytest.mark.django_db
def test_fits_rules(organization, ws):
    yt = SocialAccount.objects.create(
        workspace=ws, platform="youtube", account_platform_id="y", account_name="Y", oauth_access_token="t"
    )
    ig = SocialAccount.objects.create(
        workspace=ws,
        platform="instagram",
        account_platform_id="i",
        account_name="I",
        oauth_access_token="t",
    )
    photo = _asset(ws, organization, "a.jpg")
    short = _asset(ws, organization, "b.mp4", "video", 30)
    long = _asset(ws, organization, "c.mp4", "video", 300)
    wide = _asset(ws, organization, "d.mp4", "video", 20, 1920, 1080)
    s_ig, s_yt = stories.Target(ig, "story"), stories.Target(yt, "short")
    assert stories.fits(s_ig, photo) and stories.fits(s_ig, long)
    assert not stories.fits(s_yt, photo)
    assert stories.fits(s_yt, short)
    assert not stories.fits(s_yt, long)
    assert not stories.fits(s_yt, wide)


@pytest.mark.django_db
def test_schedule_creates_story_posts(organization, ws, fb):
    ig = SocialAccount.objects.create(
        workspace=ws,
        platform="instagram",
        account_platform_id="i",
        account_name="I",
        oauth_access_token="t",
    )
    photo = _asset(ws, organization, "a.jpg")
    targets = [stories.Target(ig, "story"), stories.Target(fb, "story")]
    when = [timezone.now() + dt.timedelta(days=1)]
    created, skipped = stories.schedule_stories(workspace=ws, author=None, assets=[photo], targets=targets, when=when)
    assert len(created) == 2 and not skipped
    for _item, target, _w in created:
        pp = target.account.platform_posts.get()
        assert pp.status == "scheduled"
        assert pp.platform_extra["post_type"] == "story"
