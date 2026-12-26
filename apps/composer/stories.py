"""Stories machine: turn old photos and videos from the library into a steady
flow of Stories and short videos across every connected network.

What each network gets from one asset:

* Instagram, Facebook: a Story (one photo, or one video).
* YouTube: a Short (vertical or square video up to 60 s). Photos are skipped.
* TikTok: the video. Photos are skipped.

Everything is created as an ordinary scheduled post, so it shows in the
calendar, retries, and reports errors like any other post.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from django.db.models import Count, Q
from django.utils import timezone

from apps.media_library.models import MediaAsset
from apps.social_accounts.models import SocialAccount

from .services import create_post

DEFAULT_TIMES = ("09:30", "13:30", "19:30")
MAX_BATCH = 60
SHORT_MAX_SECONDS = 60


@dataclass(frozen=True)
class Target:
    account: SocialAccount
    kind: str  # "story" | "short" | "video"

    @property
    def label(self) -> str:
        return {"story": "Historia", "short": "Short", "video": "Video"}[self.kind]


def _kind_for(platform: str) -> str | None:
    if platform.startswith("instagram") or platform == "facebook":
        return "story"
    if platform == "youtube":
        return "short"
    if platform == "tiktok":
        return "video"
    return None


def story_targets(workspace) -> list[Target]:
    """Connected accounts that can take a Story or a vertical video."""
    out = []
    for account in SocialAccount.objects.filter(workspace=workspace).order_by("platform", "account_name"):
        if getattr(account, "needs_reconnect", False):
            continue
        kind = _kind_for(account.platform)
        if kind:
            out.append(Target(account, kind))
    return out


def fits(target: Target, asset: MediaAsset) -> bool:
    """Whether this asset can go to this target as it is."""
    is_video = asset.media_type == MediaAsset.MediaType.VIDEO
    if target.kind == "story":
        return asset.media_type in (MediaAsset.MediaType.IMAGE, MediaAsset.MediaType.VIDEO)
    if not is_video:
        return False
    if target.kind == "short":
        short_enough = not asset.duration or asset.duration <= SHORT_MAX_SECONDS
        not_wide = not (asset.width and asset.height) or asset.height >= asset.width
        return short_enough and not_wide
    return True


def memory_candidates(workspace, *, limit=60, today=None, include_used=False):
    """Library assets worth reviving, best first.

    Order: assets from this calendar day in earlier years ("un día como hoy"),
    then assets never used in a post, oldest first. Each asset carries ``reason``.
    """
    today = today or timezone.localdate()
    qs = (
        MediaAsset.objects.filter(workspace=workspace)
        .exclude(media_type__in=["gif", "document"])
        .annotate(uses=Count("post_usages", filter=Q(post_usages__post__platform_posts__status="published")))
        .order_by("created_at")
    )
    if not include_used:
        qs = qs.filter(uses=0)
    anniversary, rest = [], []
    for asset in qs[:2000]:
        d = timezone.localtime(asset.created_at).date()
        if d.year < today.year and (d.month, d.day) == (today.month, today.day):
            asset.reason = f"Un día como hoy, {d.year}"
            anniversary.append(asset)
        else:
            asset.reason = f"Sin publicar desde {d:%d/%m/%Y}" if not asset.uses else f"Ya publicado {asset.uses}×"
            rest.append(asset)
    return (anniversary + rest)[:limit]


def parse_times(raw: str | None) -> list[dt.time]:
    times = []
    for chunk in (raw or "").replace(";", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            hh, mm = chunk.split(":")
            times.append(dt.time(int(hh), int(mm)))
        except (ValueError, TypeError):
            continue
    return sorted(set(times)) or [dt.time(*map(int, t.split(":"))) for t in DEFAULT_TIMES]


def slots(times: list[dt.time], count: int, *, tz: str, now=None, start_date: dt.date | None = None):
    """The next ``count`` future slots at the given clock times, in ``tz``."""
    zone = ZoneInfo(tz)
    now = (now or timezone.now()).astimezone(zone)
    day = start_date or now.date()
    out = []
    while len(out) < count:
        for t in times:
            when = dt.datetime.combine(day, t, tzinfo=zone)
            if when > now + dt.timedelta(minutes=2):
                out.append(when)
                if len(out) == count:
                    break
        day += dt.timedelta(days=1)
    return out


def schedule_stories(
    *,
    workspace,
    author,
    assets: list[MediaAsset],
    targets: list[Target],
    when: list[dt.datetime],
    caption: str = "",
    shuffle: bool = False,
):
    """One slot per asset; each asset goes to every target it fits.

    Returns ``(created, skipped)``: ``created`` is a list of (asset, target,
    when) and ``skipped`` a list of (asset, reason).
    """
    created, skipped = [], []
    if shuffle:
        assets = random.sample(assets, len(assets))
    for asset, slot in zip(assets, when, strict=False):
        placed = False
        for target in targets:
            if not fits(target, asset):
                continue
            post = create_post(
                workspace=workspace,
                social_account=target.account,
                caption=caption if target.kind != "story" or caption else "",
                title=f"{target.label}: {asset.filename}"[:255],
                media_asset_ids=[asset.id],
                scheduled_at=slot,
                author=author,
                status="scheduled",
            )
            if target.kind == "story":
                pp = post.platform_posts.get()
                pp.platform_extra = {**(pp.platform_extra or {}), "post_type": "story"}
                pp.save(update_fields=["platform_extra"])
            created.append((asset, target, slot))
            placed = True
        if not placed:
            skipped.append((asset, "ninguna red conectada acepta este archivo"))
    return created, skipped
