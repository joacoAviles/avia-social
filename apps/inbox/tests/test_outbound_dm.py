from datetime import timedelta

import pytest
from django.utils import timezone

from apps.inbox.models import InboxMessage
from apps.inbox.views import _dm_conversation, _group_dm_threads


def _dm(ws, acct, pm, body, ago, out=False):
    return InboxMessage.objects.create(
        workspace=ws,
        social_account=acct,
        platform_message_id=pm,
        message_type=InboxMessage.MessageType.DM,
        sender_name="ana",
        sender_handle="123",
        body=body,
        received_at=timezone.now() - timedelta(minutes=ago),
        status=InboxMessage.Status.RESOLVED if out else InboxMessage.Status.UNREAD,
        extra={"direction": "out"} if out else {},
    )


@pytest.mark.django_db
def test_conversation_shows_our_synced_messages_in_order(inbox_workspace, inbox_account):
    _dm(inbox_workspace, inbox_account, "1", "hola", 30)
    _dm(inbox_workspace, inbox_account, "2", "hola Ana!", 20, out=True)
    last = _dm(inbox_workspace, inbox_account, "3", "gracias", 10)
    sides = [(s, i.body) for s, i, _ in _dm_conversation(last)]
    assert sides == [("in", "hola"), ("out", "hola Ana!"), ("in", "gracias")]


@pytest.mark.django_db
def test_feed_thread_counts_only_incoming(inbox_workspace, inbox_account):
    _dm(inbox_workspace, inbox_account, "1", "hola", 30)
    _dm(inbox_workspace, inbox_account, "2", "hola Ana!", 5, out=True)
    rows = _group_dm_threads(InboxMessage.objects.order_by("-received_at"), 10)
    assert len(rows) == 1
    assert rows[0].body == "hola"
    assert rows[0].thread_unread == 1


@pytest.mark.django_db
def test_reply_resolves_earlier_incoming_only(inbox_workspace, inbox_account):
    from apps.inbox.tasks import resolve_answered_dms

    first = _dm(inbox_workspace, inbox_account, "1", "hola", 30)
    out = _dm(inbox_workspace, inbox_account, "2", "hola Ana!", 20, out=True)
    later = _dm(inbox_workspace, inbox_account, "3", "gracias", 10)
    for m in (first, out, later):
        m.extra = {**m.extra, "conversation_id": "c1"}
        m.save(update_fields=["extra"])
    assert resolve_answered_dms(inbox_account, "c1") == 1
    first.refresh_from_db()
    later.refresh_from_db()
    assert first.status == InboxMessage.Status.RESOLVED
    assert later.status == InboxMessage.Status.UNREAD
