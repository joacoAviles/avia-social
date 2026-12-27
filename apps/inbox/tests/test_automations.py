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


# --- DM privado a comentarios y etiquetas ---------------------------------


@pytest.fixture
def privates(monkeypatch):
    calls = []
    monkeypatch.setattr(automations, "send_private_reply", lambda **kw: calls.append(kw))
    return calls


@pytest.mark.django_db
def test_comment_rule_sends_public_reply_and_private_dm(inbox_workspace, inbox_account, sent, privates):
    _rule(inbox_workspace, dm_body="Te escribo por privado, {sender_name}")
    m = _msg(inbox_workspace, inbox_account, "c1", "precio?")
    assert automations.process_message(m.pk) == 2
    assert sent[0]["body"] == "Hola Ana"
    assert privates[0]["body"] == "Te escribo por privado, Ana"


@pytest.mark.django_db
def test_dm_only_rule_skips_public_reply(inbox_workspace, inbox_account, sent, privates):
    _rule(inbox_workspace, reply_body="", dm_body="Info por DM")
    m = _msg(inbox_workspace, inbox_account, "c1", "precio?")
    assert automations.process_message(m.pk) == 1
    assert not sent and len(privates) == 1


@pytest.mark.django_db
def test_private_dm_failure_is_logged_not_raised(inbox_workspace, inbox_account, sent, monkeypatch):
    def boom(**kw):
        raise RuntimeError("fuera de ventana")

    monkeypatch.setattr(automations, "send_private_reply", boom)
    rule = _rule(inbox_workspace, dm_body="hola")
    m = _msg(inbox_workspace, inbox_account, "c1", "precio?")
    assert automations.process_message(m.pk) == 1  # the public reply still went out
    log = AutoReplyLog.objects.get(rule=rule)
    assert log.status == "failed" and "fuera de ventana" in log.error


@pytest.mark.django_db
def test_tag_is_applied_once_and_tag_only_rule_does_not_consume_the_message(
    inbox_workspace, inbox_account, sent, privates
):
    from apps.inbox.models import ContactTagging

    _rule(inbox_workspace, name="a-tag", reply_body="", add_tag="interesado")
    _rule(inbox_workspace, name="b-answer")
    m = _msg(inbox_workspace, inbox_account, "c1", "precio?")
    assert automations.process_message(m.pk) == 1
    assert sent  # the second rule still answered
    tagging = ContactTagging.objects.get()
    assert tagging.tag.name == "interesado" and tagging.sender_id == "999"
    # same person again: no duplicate tagging
    m2 = _msg(inbox_workspace, inbox_account, "c2", "precio otra vez")
    automations.process_message(m2.pk)
    assert ContactTagging.objects.count() == 1


@pytest.mark.django_db
def test_form_requires_some_action_and_dm_only_for_comment_rules(inbox_workspace):
    from apps.inbox.forms import AutoReplyRuleForm

    base = {"name": "x", "trigger": "comment_any", "max_per_hour": 5}
    assert not AutoReplyRuleForm(base, workspace=inbox_workspace).is_valid()
    assert AutoReplyRuleForm({**base, "add_tag": "vip"}, workspace=inbox_workspace).is_valid()
    dm_rule = {**base, "trigger": "dm_any", "dm_body": "hola"}
    assert "dm_body" in AutoReplyRuleForm(dm_rule, workspace=inbox_workspace).errors


@pytest.mark.django_db
def test_private_reply_service_posts_comment_recipient(inbox_workspace, inbox_account, monkeypatch):
    from apps.inbox import services
    from providers.types import ReplyResult

    seen = {}

    class FakeProvider:
        def send_private_reply(self, **kw):
            seen.update(kw)
            return ReplyResult(platform_message_id="m_1")

    monkeypatch.setattr(services, "get_provider", lambda *a, **k: FakeProvider())
    monkeypatch.setattr("apps.publisher.engine._resolve_publish_credentials", lambda acct: {})
    m = _msg(inbox_workspace, inbox_account, "c77", "hola")
    assert services.send_private_reply(message=m, body="DM!") == "m_1"
    assert seen["comment_id"] == "c77" and seen["text"] == "DM!"
    dm = _msg(inbox_workspace, inbox_account, "d1", "hola", kind="dm")
    from providers.exceptions import MessagingError

    with pytest.raises(MessagingError):
        services.send_private_reply(message=dm, body="x")


# --- adjuntos (video / imagen) por DM -------------------------------------


def _asset(ws, media_type="video"):
    from django.core.files.base import ContentFile

    from apps.media_library.models import MediaAsset

    asset = MediaAsset(workspace=ws, organization=ws.organization, filename="demo.mp4", media_type=media_type)
    asset.file.save("demo.mp4", ContentFile(b"x"), save=False)
    asset.save()
    return asset


@pytest.mark.django_db
def test_comment_rule_sends_private_reply_with_video(inbox_workspace, inbox_account, sent, monkeypatch):
    calls = []
    monkeypatch.setattr(automations, "send_private_reply_with_media", lambda **kw: calls.append(kw))
    asset = _asset(inbox_workspace)
    _rule(inbox_workspace, reply_body="", dm_body="Mira el video, {sender_name}", attachment=asset)
    m = _msg(inbox_workspace, inbox_account, "c1", "precio?")
    assert automations.process_message(m.pk) == 1
    assert calls[0]["body"] == "Mira el video, Ana" and calls[0]["asset"] == asset


@pytest.mark.django_db
def test_dm_rule_sends_text_then_video(inbox_workspace, inbox_account, sent, monkeypatch):
    media = []
    monkeypatch.setattr(automations, "send_media_dm", lambda **kw: media.append(kw))
    asset = _asset(inbox_workspace)
    _rule(inbox_workspace, trigger="dm_keyword", keywords="video", reply_body="Aquí va", attachment=asset)
    m = _msg(inbox_workspace, inbox_account, "d1", "quiero el VIDEO", kind="dm")
    assert automations.process_message(m.pk) == 1
    assert sent[0]["body"] == "Aquí va" and media[0]["asset"] == asset


@pytest.mark.django_db
def test_attachment_failure_is_logged_after_text_went_out(inbox_workspace, inbox_account, sent, monkeypatch):
    def boom(**kw):
        raise RuntimeError("ventana cerrada")

    monkeypatch.setattr(automations, "send_media_dm", boom)
    rule = _rule(
        inbox_workspace,
        trigger="dm_keyword",
        keywords="video",
        reply_body="Aquí va",
        attachment=_asset(inbox_workspace),
    )
    m = _msg(inbox_workspace, inbox_account, "d1", "video", kind="dm")
    assert automations.process_message(m.pk) == 1
    log = AutoReplyLog.objects.get(rule=rule)
    assert log.status == "failed" and "Adjunto" in log.error


@pytest.mark.django_db
def test_send_media_dm_posts_attachment_to_the_sender(inbox_workspace, inbox_account, monkeypatch, settings):
    from apps.inbox import services
    from providers.types import ReplyResult

    settings.APP_URL = "https://social.example.cl"
    seen = {}

    class FakeProvider:
        def send_media_message(self, **kw):
            seen.update(kw)
            return ReplyResult(platform_message_id="m_9")

    monkeypatch.setattr(services, "get_provider", lambda *a, **k: FakeProvider())
    monkeypatch.setattr("apps.publisher.engine._resolve_publish_credentials", lambda acct: {})
    m = _msg(inbox_workspace, inbox_account, "d2", "hola", kind="dm")
    m.extra = {"sender_id": "IG-1"}
    m.save(update_fields=["extra"])
    asset = _asset(inbox_workspace)
    assert services.send_media_dm(message=m, asset=asset) == "m_9"
    assert seen["recipient_id"] == "IG-1" and seen["media_type"] == "video"
    assert seen["url"].startswith("https://social.example.cl/")


def test_media_payload_shape_and_guards():
    from providers.exceptions import MessagingError
    from providers.meta_messaging import build_media_payload

    body = build_media_payload("u1", "video", "https://cdn.example.cl/a.mp4")
    assert body["recipient"] == {"id": "u1"}
    assert body["message"]["attachment"] == {
        "type": "video",
        "payload": {"url": "https://cdn.example.cl/a.mp4", "is_reusable": True},
    }
    assert body["messaging_type"] == "RESPONSE"
    with pytest.raises(MessagingError):
        build_media_payload("u1", "document", "https://x/a.pdf")
    with pytest.raises(MessagingError):
        build_media_payload("u1", "video", "http://x/a.mp4")


@pytest.mark.django_db
def test_form_offers_only_workspace_media_and_accepts_attachment_only(inbox_workspace):
    from apps.inbox.forms import AutoReplyRuleForm

    asset = _asset(inbox_workspace)
    base = {"name": "x", "trigger": "comment_any", "max_per_hour": 5, "attachment": str(asset.pk)}
    form = AutoReplyRuleForm(base, workspace=inbox_workspace)
    assert form.is_valid(), form.errors
    dm = {**base, "trigger": "dm_any"}
    assert "reply_body" in AutoReplyRuleForm(dm, workspace=inbox_workspace).errors
