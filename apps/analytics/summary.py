"""Metrics summed across every connected network.

Per account we reuse ``account_analytics_bundle`` — the same numbers the
single-account page shows — and add them up. Platforms name the same thing
differently (likes/reactions, comments/replies, shares/reposts, views/
impressions/plays), so those are folded into one column. Rates are never
summed: the combined engagement rate is recomputed from the summed parts.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from apps.social_accounts.models import SocialAccount

from .growth import account_growth
from .services import _derive_metric, account_analytics_bundle

logger = logging.getLogger(__name__)

# column -> platform metric keys folded into it
COLUMNS: dict[str, tuple[str, ...]] = {
    "views": ("views", "impressions", "plays"),
    "reach": ("reach",),
    "likes": ("likes", "reactions"),
    "comments": ("comments", "replies"),
    "shares": ("shares", "reposts"),
    "saves": ("saves",),
    "clicks": ("clicks", "outbound"),
}
LABELS = {
    "views": "Vistas",
    "reach": "Alcance",
    "likes": "Likes / reacciones",
    "comments": "Comentarios",
    "shares": "Compartidos",
    "saves": "Guardados",
    "clicks": "Clics",
}
ENGAGEMENT_PARTS = ("likes", "comments", "shares", "saves")


@dataclass
class Row:
    label: str
    platform: str = ""
    accounts: int = 0
    current: dict[str, float] = field(default_factory=dict)
    previous: dict[str, float] = field(default_factory=dict)
    followers: int = 0
    new_followers: int | None = None

    def add(self, key: str, cur: float, prev: float) -> None:
        self.current[key] = self.current.get(key, 0.0) + cur
        self.previous[key] = self.previous.get(key, 0.0) + prev

    @property
    def engagement(self) -> float | None:
        base = self.current.get("views") or self.current.get("reach")
        if not base:
            return None
        parts = sum(self.current.get(k, 0.0) for k in ENGAGEMENT_PARTS)
        return round(parts / base * 100, 2)

    def delta(self, key: str) -> float | None:
        prev = self.previous.get(key, 0.0)
        if not prev:
            return None
        return round((self.current.get(key, 0.0) - prev) / prev * 100, 1)


def _account_values(account: SocialAccount, days: int) -> dict[str, tuple[float, float]]:
    """``{column: (current, previous)}`` for one account over ``days``."""
    bundle = account_analytics_bundle(account, days)
    out: dict[str, tuple[float, float]] = {}
    series_map = bundle.get("series_map")
    for column, keys in COLUMNS.items():
        cur = prev = 0.0
        for key in keys:
            if series_map is not None:
                series = series_map.get(key)
                if not series:
                    continue
                prev += sum(series[:days])
                cur += sum(series[days:])
            else:  # YouTube's native bundle has no daily series
                try:
                    dm = _derive_metric(bundle, key, days)
                except Exception:
                    continue
                if dm.available:
                    cur += dm.value
        if cur or prev:
            out[column] = (cur, prev)
    return out


def build_summary(workspace, days: int):
    accounts = list(
        SocialAccount.objects.filter(
            workspace=workspace, connection_status=SocialAccount.ConnectionStatus.CONNECTED
        ).order_by("platform", "account_name")
    )
    total = Row(label="Total")
    platforms: dict[str, Row] = {}
    rows: list[Row] = []
    failed: list[str] = []

    for acct in accounts:
        row = Row(label=acct.account_name or acct.account_handle, platform=acct.platform, accounts=1)
        try:
            for column, (cur, prev) in _account_values(acct, days).items():
                row.add(column, cur, prev)
        except Exception:
            logger.exception("Summary: metrics failed for account %s", acct.id)
            failed.append(row.label)
        growth = account_growth(acct, days)
        row.followers = growth.current or 0
        row.new_followers = growth.gained
        rows.append(row)

        prow = platforms.setdefault(acct.platform, Row(label=acct.get_platform_display(), platform=acct.platform))
        prow.accounts += 1
        for column in row.current:
            prow.add(column, row.current[column], row.previous.get(column, 0.0))
        prow.followers += row.followers
        if row.new_followers is not None:
            prow.new_followers = (prow.new_followers or 0) + row.new_followers

    for prow in platforms.values():
        total.accounts += prow.accounts
        for column in prow.current:
            total.add(column, prow.current[column], prow.previous.get(column, 0.0))
        total.followers += prow.followers
        if prow.new_followers is not None:
            total.new_followers = (total.new_followers or 0) + prow.new_followers

    return total, sorted(platforms.values(), key=lambda r: r.label), rows, failed
