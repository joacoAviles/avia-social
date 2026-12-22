"""Follower growth per network and combined.

Reads the daily ``followers`` snapshots already written by the analytics sync
(``AccountInsightsSnapshot``). Growth is the difference between the first and
last snapshot inside the window, so it is only as good as the history we hold:
an account connected yesterday has one day of data and shows no growth yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from django.utils import timezone

from apps.social_accounts.models import SocialAccount

from .models import AccountInsightsSnapshot


@dataclass
class AccountGrowth:
    account: SocialAccount
    current: int | None
    start: int | None
    series: list[tuple[date, int]] = field(default_factory=list)

    @property
    def gained(self) -> int | None:
        if self.current is None or self.start is None:
            return None
        return self.current - self.start

    @property
    def pct(self) -> float | None:
        if self.gained is None or not self.start:
            return None
        return round(self.gained / self.start * 100, 2)


def account_growth(account: SocialAccount, days: int) -> AccountGrowth:
    since = timezone.localdate() - timedelta(days=days)
    rows = list(
        AccountInsightsSnapshot.objects.filter(social_account=account, metric_key="followers", date__gte=since)
        .order_by("date")
        .values_list("date", "value")
    )
    series = [(d, int(v)) for d, v in rows]
    current = series[-1][1] if series else (account.follower_count or None)
    start = series[0][1] if len(series) > 1 else None
    return AccountGrowth(account=account, current=current, start=start, series=series)


def workspace_growth(workspace, days: int = 30):
    """Per-account growth, per-platform totals and the grand total."""
    accounts = SocialAccount.objects.filter(
        workspace=workspace, connection_status=SocialAccount.ConnectionStatus.CONNECTED
    ).order_by("platform", "account_name")
    per_account = [account_growth(a, days) for a in accounts]

    platforms: dict[str, dict] = {}
    for g in per_account:
        row = platforms.setdefault(g.account.platform, {"current": 0, "gained": 0, "tracked": 0, "accounts": 0})
        row["accounts"] += 1
        row["current"] += g.current or 0
        if g.gained is not None:
            row["gained"] += g.gained
            row["tracked"] += 1

    total = {
        "current": sum(r["current"] for r in platforms.values()),
        "gained": sum(r["gained"] for r in platforms.values()),
        "tracked": sum(r["tracked"] for r in platforms.values()),
    }
    return per_account, platforms, total
