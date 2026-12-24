from datetime import timedelta

import pytest
from django.utils import timezone

from apps.inbox import fans
from apps.inbox.models import InboxMessage


def _msg(ws, acct, pm, who, kind, ago_days, handle=""):
    return InboxMessage.objects.create(
        workspace=ws,
        social_account=acct,
        platform_message_id=pm,
        message_type=kind,
        sender_name=who,
        sender_handle=handle,
        body="x",
        received_at=timezone.now() - timedelta(days=ago_days),
    )


@pytest.mark.django_db
def test_top_fans_weights_dms_over_comments(inbox_workspace, inbox_account):
    C, D = InboxMessage.MessageType.COMMENT, InboxMessage.MessageType.DM  # noqa: N806
    _msg(inbox_workspace, inbox_account, "1", "Ana", C, 1, "ana")
    _msg(inbox_workspace, inbox_account, "2", "Ana", C, 2, "ana")
    _msg(inbox_workspace, inbox_account, "3", "Beto", D, 1, "beto")
    _msg(inbox_workspace, inbox_account, "4", "Beto", D, 2, "beto")
    _msg(inbox_workspace, inbox_account, "5", "Beto", C, 3, "beto")
    ranked = fans.top_fans(inbox_workspace, days=30)
    assert [f.identity for f in ranked] == ["beto", "ana"]
    assert ranked[0].score == 5 and ranked[0].dms == 2 and ranked[0].comments == 1
    assert ranked[1].score == 2


@pytest.mark.django_db
def test_top_fans_respects_window(inbox_workspace, inbox_account):
    _msg(inbox_workspace, inbox_account, "1", "Viejo", InboxMessage.MessageType.COMMENT, 200, "viejo")
    assert fans.top_fans(inbox_workspace, days=30) == []


@pytest.mark.django_db
def test_new_contacts_excludes_people_seen_before(inbox_workspace, inbox_account):
    C = InboxMessage.MessageType.COMMENT  # noqa: N806
    _msg(inbox_workspace, inbox_account, "1", "Vieja", C, 40, "vieja")
    _msg(inbox_workspace, inbox_account, "2", "Vieja", C, 1, "vieja")
    first = _msg(inbox_workspace, inbox_account, "3", "Nueva", C, 3, "nueva")
    _msg(inbox_workspace, inbox_account, "4", "Nueva", C, 1, "nueva")
    people = fans.new_contacts(inbox_workspace, days=7)
    assert [p.identity for p in people] == ["nueva"]
    assert people[0].first_message_id == str(first.id)
    assert people[0].comments == 2 and people[0].greeted is False


@pytest.mark.django_db
def test_new_contact_marked_greeted_after_sent_reply(inbox_workspace, inbox_account):
    from apps.inbox.models import InboxReply

    first = _msg(inbox_workspace, inbox_account, "1", "Nueva", InboxMessage.MessageType.DM, 1, "nueva")
    InboxReply.objects.create(inbox_message=first, body="hola", status=InboxReply.Status.SENT)
    assert fans.new_contacts(inbox_workspace, days=7)[0].greeted is True


def test_greeting_text_uses_first_name():
    assert fans.greeting_text("@maria perez", "AVIA").startswith("¡Hola maria!")


@pytest.mark.django_db
def test_fans_and_growth_pages_render(client, inbox_workspace, inbox_account, org_owner):
    from apps.members.models import WorkspaceMembership

    WorkspaceMembership.objects.create(
        user=org_owner, workspace=inbox_workspace, workspace_role=WorkspaceMembership.WorkspaceRole.OWNER
    )
    _msg(inbox_workspace, inbox_account, "1", "Nueva", InboxMessage.MessageType.COMMENT, 1, "nueva")
    client.force_login(org_owner)
    r = client.get(f"/workspace/{inbox_workspace.id}/inbox/fans/")
    assert r.status_code == 200 and b"Nueva" in r.content and b"Saludar" in r.content
    g = client.get(f"/workspace/{inbox_workspace.id}/analytics/growth/")
    assert g.status_code == 200 and b"Crecimiento" in g.content


@pytest.mark.django_db
def test_dms_are_grouped_per_person_and_conversation_is_chronological(inbox_workspace, inbox_account):
    from apps.inbox.views import _dm_conversation, _group_dm_threads

    D, C = InboxMessage.MessageType.DM, InboxMessage.MessageType.COMMENT  # noqa: N806
    old = _msg(inbox_workspace, inbox_account, "1", "Ana", D, 3, "ana")
    _msg(inbox_workspace, inbox_account, "2", "Ana", D, 2, "ana")
    new = _msg(inbox_workspace, inbox_account, "3", "Ana", D, 1, "ana")
    _msg(inbox_workspace, inbox_account, "4", "Beto", D, 1, "beto")
    _msg(inbox_workspace, inbox_account, "5", "Cami", C, 1, "cami")
    qs = InboxMessage.objects.for_workspace(inbox_workspace.id)
    rows = _group_dm_threads(list(qs), 50)
    assert len(rows) == 3  # Ana, Beto, Cami
    ana = next(r for r in rows if r.sender_handle == "ana")
    assert ana.id == new.id and ana.thread_count == 3
    convo = _dm_conversation(new)
    assert [c[1].id for c in convo][0] == old.id and len(convo) == 3
