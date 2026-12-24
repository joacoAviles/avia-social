"""Top fans and first-time contacts, derived from what the inbox already holds.

No platform exposes "who followed me today" to an app, so a *new contact* here is
the first person-level signal the platforms do give us: someone whose first
comment, mention or DM arrived inside the window. They are the people worth
greeting. A *top fan* is whoever interacts most, weighted so that a DM or a
mention counts for more than a comment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.db.models import Case, CharField, Count, F, Max, Min, Q, Value, When
from django.utils import timezone

from .models import InboxMessage, InboxReply

# Weight of one interaction. A DM or a mention is a deliberate act.
WEIGHTS = {
    InboxMessage.MessageType.COMMENT: 1,
    InboxMessage.MessageType.MENTION: 2,
    InboxMessage.MessageType.DM: 2,
    InboxMessage.MessageType.REVIEW: 3,
}

MAX_NEW_SCAN = 2000


@dataclass
class Fan:
    platform: str
    identity: str
    name: str
    avatar_url: str
    comments: int = 0
    dms: int = 0
    mentions: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    score: int = 0
    accounts: set[str] = field(default_factory=set)
    greeted: bool = False
    first_message_id: str = ""

    @property
    def total(self) -> int:
        return self.comments + self.dms + self.mentions


def _identity():
    """The stable handle of a sender, falling back to their display name."""
    return Case(
        When(~Q(sender_handle=""), then=F("sender_handle")),
        default=F("sender_name"),
        output_field=CharField(),
    )


def _base(workspace):
    return (
        InboxMessage.objects.for_workspace(workspace.id)
        .exclude(extra__has_key="direction")
        .annotate(identity=_identity())
    )


def _score(comments: int, dms: int, mentions: int) -> int:
    return (
        comments * WEIGHTS[InboxMessage.MessageType.COMMENT]
        + dms * WEIGHTS[InboxMessage.MessageType.DM]
        + mentions * WEIGHTS[InboxMessage.MessageType.MENTION]
    )


def top_fans(workspace, *, days: int | None = 90, limit: int = 25, platform: str | None = None) -> list[Fan]:
    """Rank the people who interact most with the workspace's accounts."""
    qs = _base(workspace)
    if days:
        qs = qs.filter(received_at__gte=timezone.now() - timedelta(days=days))
    if platform:
        qs = qs.filter(social_account__platform=platform)

    rows = (
        qs.exclude(identity="")
        .values("social_account__platform", "identity")
        .annotate(
            name=Max("sender_name"),
            avatar=Max("sender_avatar_url"),
            comments=Count("id", filter=Q(message_type=InboxMessage.MessageType.COMMENT)),
            dms=Count("id", filter=Q(message_type=InboxMessage.MessageType.DM)),
            mentions=Count("id", filter=Q(message_type=InboxMessage.MessageType.MENTION)),
            first_seen=Min("received_at"),
            last_seen=Max("received_at"),
        )
    )
    fans = [
        Fan(
            platform=r["social_account__platform"],
            identity=r["identity"],
            name=r["name"] or r["identity"],
            avatar_url=r["avatar"] or "",
            comments=r["comments"],
            dms=r["dms"],
            mentions=r["mentions"],
            first_seen=r["first_seen"],
            last_seen=r["last_seen"],
            score=_score(r["comments"], r["dms"], r["mentions"]),
        )
        for r in rows
    ]
    fans.sort(key=lambda f: (-f.score, -(f.last_seen.timestamp() if f.last_seen else 0)))
    return fans[:limit]


def new_contacts(workspace, *, days: int = 7, platform: str | None = None) -> list[Fan]:
    """People whose first-ever message reached us inside the last ``days`` days.

    Each carries the id of that first message, so a greeting can be sent as a
    reply to it, and whether a reply has already gone out.
    """
    since = timezone.now() - timedelta(days=days)
    recent = _base(workspace).filter(received_at__gte=since).exclude(identity="")
    if platform:
        recent = recent.filter(social_account__platform=platform)

    seen_before = set(
        _base(workspace)
        .filter(received_at__lt=since)
        .exclude(identity="")
        .values_list("social_account__platform", "identity")
        .distinct()
    )

    people: dict[tuple[str, str], Fan] = {}
    for msg in recent.select_related("social_account").order_by("received_at")[:MAX_NEW_SCAN]:
        key = (msg.social_account.platform, msg.identity)
        if key in seen_before:
            continue
        fan = people.get(key)
        if fan is None:
            fan = people[key] = Fan(
                platform=key[0],
                identity=key[1],
                name=msg.sender_name or key[1],
                avatar_url=msg.sender_avatar_url or "",
                first_seen=msg.received_at,
                first_message_id=str(msg.id),
            )
        fan.last_seen = msg.received_at
        fan.accounts.add(msg.social_account.account_name)
        if msg.message_type == InboxMessage.MessageType.DM:
            fan.dms += 1
        elif msg.message_type == InboxMessage.MessageType.MENTION:
            fan.mentions += 1
        else:
            fan.comments += 1
        fan.score = _score(fan.comments, fan.dms, fan.mentions)

    if people:
        first_ids = [f.first_message_id for f in people.values()]
        answered = set(
            InboxReply.objects.filter(inbox_message_id__in=first_ids, status=InboxReply.Status.SENT).values_list(
                "inbox_message_id", flat=True
            )
        )
        for fan in people.values():
            fan.greeted = fan.first_message_id in {str(a) for a in answered}

    return sorted(people.values(), key=lambda f: f.first_seen or timezone.now(), reverse=True)


def greeting_text(fan_name: str, account_name: str = "") -> str:
    """Default welcome message; the operator edits it before sending."""
    first = (fan_name or "").split(" ")[0].lstrip("@")
    base = f"¡Hola {first}! Gracias por escribirnos"
    return (
        f"{base} en {account_name}. ¿En qué te podemos ayudar?"
        if account_name
        else f"{base}. ¿En qué te podemos ayudar?"
    )


_ = Value  # keep the import used by tooling that scans for ORM helpers
