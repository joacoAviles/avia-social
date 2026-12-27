"""Difundir: one video, every network, each in the format that fits it.

Upload (or pick) a single video and choose accounts. One scheduled post is
created per account with the right format:

* Instagram: Reel.
* Facebook: Reel when vertical and up to 90 s, otherwise a normal video.
* YouTube: Short when vertical and up to 60 s, otherwise a normal video.
* TikTok: video.

Optionally each Instagram/Facebook account also gets a Story of the same file.
Posts are staggered so every network does not fire in the same second.
"""

from __future__ import annotations

import datetime as dt

from apps.media_library.models import MediaAsset
from apps.social_accounts.models import SocialAccount

from .services import create_post

REEL_MAX_SECONDS = 90
SHORT_MAX_SECONDS = 60


def is_vertical(asset: MediaAsset) -> bool:
    if asset.width and asset.height:
        return asset.height >= asset.width
    return True  # unknown: assume it was shot for phones


def format_for(
    platform: str, asset: MediaAsset, *, reel_max: int = REEL_MAX_SECONDS, short_max: int = SHORT_MAX_SECONDS
) -> str | None:
    """Post type hint for this platform, or None if it cannot take a video."""
    seconds = asset.duration or 0
    if platform.startswith("instagram"):
        return "reel"
    if platform == "facebook":
        return "reel" if is_vertical(asset) and seconds <= reel_max else "video"
    if platform == "youtube":
        return "short" if is_vertical(asset) and seconds <= short_max else "video"
    if platform == "tiktok":
        return "video"
    return None


def video_accounts(workspace) -> list[SocialAccount]:
    return [
        a
        for a in SocialAccount.objects.filter(workspace=workspace).order_by("platform", "account_name")
        if format_for(a.platform, _PROBE) and not getattr(a, "needs_reconnect", False)
    ]


class _Probe:
    duration = 0
    width = 0
    height = 0


_PROBE = _Probe()


def broadcast_video(
    *,
    workspace,
    author,
    asset: MediaAsset,
    accounts: list[SocialAccount],
    start: dt.datetime,
    caption: str = "",
    title: str = "",
    stagger_minutes: int = 10,
    also_story: bool = False,
    caption_suffix: str = "",
    reel_max: int = REEL_MAX_SECONDS,
    short_max: int = SHORT_MAX_SECONDS,
    cover_asset: MediaAsset | None = None,
):
    """Schedule ``asset`` on every account. Returns a list of (account, kind, when)."""
    if asset.media_type != MediaAsset.MediaType.VIDEO:
        raise ValueError("Difundir necesita un video.")
    created = []
    step = max(0, stagger_minutes)
    n = 0
    for account in accounts:
        kind = format_for(account.platform, asset, reel_max=reel_max, short_max=short_max)
        if not kind:
            continue
        kinds = [kind]
        if also_story and (account.platform.startswith("instagram") or account.platform == "facebook"):
            kinds.append("story")
        for k in kinds:
            when = start + dt.timedelta(minutes=step * n)
            n += 1
            post = create_post(
                workspace=workspace,
                social_account=account,
                caption="" if k == "story" else "\n\n".join(x for x in (caption, caption_suffix) if x),
                title=(title or asset.filename)[:255],
                media_asset_ids=[asset.id],
                scheduled_at=when,
                author=author,
                status="scheduled",
            )
            pp = post.platform_posts.get()
            extra = {**(pp.platform_extra or {}), "post_type": k}
            if cover_asset and account.platform == "youtube":
                extra["thumbnail_asset_id"] = str(cover_asset.id)
            pp.platform_extra = extra
            pp.save(update_fields=["platform_extra"])
            created.append((account, k, when))
    return created
