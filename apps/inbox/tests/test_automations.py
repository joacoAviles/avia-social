import datetime as dt
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.inbox import automations
from apps.inbox.models import AutoReplyLog, AutoReplyRule, InboxMessage


def _msg(ws, acct, pm, body, *, kind="comment", ago=5, handle="999"):
    return InboxMessage.objects.create(
        workspace=ws,
        social_account=acct,
        platform_message_id=pm,
        message_type=kind,
        sender_name="Ana",
        sender_handle=handle,
        body=body,
        received_at=timezone.now() - timedelta(minutes=ago),
        status=InboxMessage.Status.UNREAD,
        extra={},
    )


def _rule(ws, **kw):
    data = dict(
        workspace=ws,
        name="r",
        trigger="comment_keyword",
        keywords="Precio, cotización",
        reply_body="Hola {sender_name}",
    )
    data.update(kw)
    return AutoReplyRule.objects.create(**data)


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(automations, "send_reply", lambda **kw: calls.append(kw))
    return calls


@pytest.mark.django_db
def test_keyword_match_ignores_case_and_accents(inbox_workspace, inbox_account, sent):
    _rule(inbox_workspace)
    m = _msg(inbox_workspace, inbox_account, "c1", "Quiero una COTIZACION porfa")
    assert automations.process_message(m.pk) == 1
    assert sent[0]["body"] == "Hola Ana"


@pytest.mark.django_db
def test_no_match_no_reply(inbox_workspace, inbox_account, sent):
    _rule(inbox_workspace)
    m = _msg(inbox_workspace, inbox_account, "c1", "qué lindo")
    assert automations.process_message(m.pk) == 0 and not sent


@pytest.mark.django_db
def test_answers_each_message_once(inbox_workspace, inbox_account, sent):
    _rule(inbox_workspace, trigger="comment_any")
    m = _msg(inbox_workspace, inbox_account, "c1", "hola")
    automations.process_message(m.pk)
    automations.process_message(m.pk)
    assert len(sent) == 1 and AutoReplyLog.objects.count() == 1


@pytest.mark.django_db
def test_skips_old_backlog_and_our_own_activity(inbox_workspace, inbox_account, sent):
    _rule(inbox_workspace, trigger="comment_any")
    old = _msg(inbox_workspace, inbox_account, "c1", "hola", ago=60 * 24)
    own = _msg(inbox_workspace, inbox_account, "c2", "hola", handle=str(inbox_account.account_platform_id))
    assert automations.process_message(old.pk) == 0
    assert automations.process_message(own.pk) == 0 and not sent


@pytest.mark.django_db
def test_paused_rule_and_hourly_cap(inbox_workspace, inbox_account, sent):
    _rule(inbox_workspace, trigger="comment_any", enabled=False)
    m = _msg(inbox_workspace, inbox_account, "c1", "hola")
    assert automations.process_message(m.pk) == 0
    AutoReplyRule.objects.all().update(enabled=True, max_per_hour=1)
    assert automations.process_message(m.pk) == 1
    m2 = _msg(inbox_workspace, inbox_account, "c2", "hola")
    assert automations.process_message(m2.pk) == 0


@pytest.mark.django_db
def test_failed_send_is_logged_not_raised(inbox_workspace, inbox_account, monkeypatch):
    def boom(**kw):
        raise RuntimeError("Meta refused")

    monkeypatch.setattr(automations, "send_reply", boom)
    _rule(inbox_workspace, trigger="comment_any")
    m = _msg(inbox_workspace, inbox_account, "c1", "hola")
    assert automations.process_message(m.pk) == 0
    log = AutoReplyLog.objects.get()
    assert log.status == "failed" and "refused" in log.error


@pytest.mark.django_db
def test_dm_rule_only_for_dms(inbox_workspace, inbox_account, sent):
    _rule(inbox_workspace, trigger="dm_any")
    c = _msg(inbox_workspace, inbox_account, "c1", "hola", kind="comment")
    d = _msg(inbox_workspace, inbox_account, "d1", "hola", kind="dm")
    assert automations.process_message(c.pk) == 0
    assert automations.process_message(d.pk) == 1


def test_window_crossing_midnight():
    rule = AutoReplyRule(window_start=dt.time(20, 0), window_end=dt.time(9, 0))
    zone = automations.TZ
    assert automations.in_window(rule, dt.datetime(2026, 12, 26, 23, 0, tzinfo=zone))
    assert automations.in_window(rule, dt.datetime(2026, 12, 26, 7, 0, tzinfo=zone))
    assert not automations.in_window(rule, dt.datetime(2026, 12, 26, 12, 0, tzinfo=zone))


@pytest.mark.django_db
def test_versions_are_picked_from_separator(inbox_workspace, inbox_account):
    rule = _rule(inbox_workspace, reply_body="uno\n---\ndos")
    m = _msg(inbox_workspace, inbox_account, "c1", "precio")
    assert {automations.pick_body(rule, m) for _ in range(40)} == {"uno", "dos"}


@pytest.mark.django_db
def test_form_requires_keywords_and_both_window_times(inbox_workspace):
    from apps.inbox.forms import AutoReplyRuleForm

    bad = AutoReplyRuleForm(
        {"name": "x", "trigger": "comment_keyword", "reply_body": "hi", "max_per_hour": 5, "window_start": "09:00"},
        workspace=inbox_workspace,
    )
    assert not bad.is_valid() and {"keywords", "window_end"} <= set(bad.errors)
    ok = AutoReplyRuleForm(
        {"name": "x", "trigger": "comment_any", "reply_body": "hi", "max_per_hour": 5}, workspace=inbox_workspace
    )
    assert ok.is_valid()
