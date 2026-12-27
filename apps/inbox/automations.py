"""Automatic replies: rules defined in settings answer new comments and DMs.

Safety rails, all enforced here:

* Only messages that arrived in the last ``MAX_AGE`` are answered, so turning a
  rule on never replies to the old backlog.
* Never answers our own activity, a message already answered by a person, or
  the same message twice (``AutoReplyLog`` is unique per rule and message).
* ``max_per_hour`` caps each rule. Wording can vary between versions.
* A comment rule can also DM the author (``dm_body``, a Meta private reply) and
  tag them (``add_tag``); a tag alone does not count as an answer.
* DMs go through ``send_reply``, which enforces Meta's reply windows and
  permissions; a refusal is logged as failed and never raised.
"""

from __future__ import annotations

import datetime as dt
import logging
import random
import unicodedata
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from .models import AutoReplyLog, AutoReplyRule, ContactTag, ContactTagging, InboxMessage
from .services import send_media_dm, send_private_reply, send_private_reply_with_media, send_reply

logger = logging.getLogger(__name__)

MAX_AGE = dt.timedelta(hours=6)
TZ = ZoneInfo("America/Santiago")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def keyword_list(raw: str) -> list[str]:
    return [k for k in (_fold(p).strip() for p in (raw or "").replace("\n", ",").split(",")) if k]


def in_window(rule: AutoReplyRule, now: dt.datetime) -> bool:
    if not rule.window_start or not rule.window_end:
        return True
    t = now.astimezone(TZ).time()
    if rule.window_start <= rule.window_end:
        return rule.window_start <= t < rule.window_end
    return t >= rule.window_start or t < rule.window_end  # crosses midnight


def matches(rule: AutoReplyRule, message: InboxMessage) -> bool:
    is_dm = message.message_type == InboxMessage.MessageType.DM
    is_comment = message.message_type in (InboxMessage.MessageType.COMMENT, InboxMessage.MessageType.MENTION)
    trig = AutoReplyRule.Trigger
    if rule.trigger in (trig.DM_ANY, trig.DM_KEYWORD) and not is_dm:
        return False
    if rule.trigger in (trig.COMMENT_ANY, trig.COMMENT_KEYWORD) and not is_comment:
        return False
    if rule.trigger in (trig.COMMENT_KEYWORD, trig.DM_KEYWORD):
        body = _fold(message.body)
        return any(k in body for k in keyword_list(rule.keywords))
    return True


def pick_body(rule: AutoReplyRule, message: InboxMessage, raw: str | None = None) -> str:
    raw = rule.reply_body if raw is None else raw
    versions = [v.strip() for v in raw.split("\n---\n") if v.strip()] or [raw]
    text = random.choice(versions)
    for key, value in {
        "sender_name": message.sender_name or "",
        "account_name": message.social_account.account_name,
    }.items():
        text = text.replace(f"{{{key}}}", value)
    return text.strip()


def _is_ours(message: InboxMessage) -> bool:
    account = message.social_account
    ours = {str(account.account_platform_id), str(account.webhook_target_id or "")} - {""}
    return message.sender_handle in ours or (message.extra or {}).get("direction") == "out"


def process_message(message_id) -> int:
    """Apply every enabled rule to one message. Returns replies sent."""
    try:
        message = InboxMessage.objects.select_related("social_account").get(pk=message_id)
    except InboxMessage.DoesNotExist:
        return 0
    from apps.settings_manager.automation import ws as ws_setting

    if not ws_setting(message.workspace_id, "autoreply.enabled"):
        return 0
    max_age = dt.timedelta(hours=ws_setting(message.workspace_id, "autoreply.max_age_hours") or 6)
    now = timezone.now()
    if message.status != InboxMessage.Status.UNREAD or now - message.received_at > max_age:
        return 0
    if _is_ours(message) or message.replies.exists():
        return 0
    rules = AutoReplyRule.objects.for_workspace(message.workspace_id).filter(enabled=True)
    rules = rules.filter(Q(social_account__isnull=True) | Q(social_account=message.social_account))
    sent = 0
    for rule in rules:
        if not matches(rule, message) or not in_window(rule, now):
            continue
        hour_ago = now - dt.timedelta(hours=1)
        if rule.logs.filter(created_at__gte=hour_ago).count() >= rule.max_per_hour:
            continue
        try:
            with transaction.atomic():
                log = AutoReplyLog.objects.create(rule=rule, inbox_message=message, status=AutoReplyLog.Status.SENT)
        except IntegrityError:
            continue
        errors = []
        acted = False
        if rule.add_tag.strip():
            tag_sender(message, rule.add_tag)
        asset = rule.attachment
        if rule.reply_body.strip():
            acted = True
            try:
                send_reply(message=message, body=pick_body(rule, message), author=None)
                sent += 1
            except Exception as exc:  # a refused reply must never break the sync
                logger.warning("auto reply rule %s failed: %s", rule.pk, exc)
                errors.append(str(exc))
            else:
                if asset and message.message_type == "dm":
                    try:
                        send_media_dm(message=message, asset=asset)
                    except Exception as exc:
                        logger.warning("auto reply attachment rule %s failed: %s", rule.pk, exc)
                        errors.append("Adjunto: " + str(exc))
        if message.message_type in COMMENT_TYPES and (rule.dm_body.strip() or asset):
            acted = True
            body = pick_body(rule, message, rule.dm_body) if rule.dm_body.strip() else ""
            try:
                if asset and body:
                    send_private_reply_with_media(message=message, body=body, asset=asset)
                elif body:
                    send_private_reply(message=message, body=body)
                else:
                    errors.append("Adjunto: escribe también un texto de DM; Meta abre la conversación con un texto.")
                if body:
                    sent += 1
            except Exception as exc:
                logger.warning("auto private reply rule %s failed: %s", rule.pk, exc)
                errors.append("DM privado: " + str(exc))
        if errors:
            log.status = AutoReplyLog.Status.FAILED
            log.error = " | ".join(errors)[:500]
            log.save(update_fields=["status", "error"])
        if acted:
            break  # one automatic answer per message
    return sent


COMMENT_TYPES = ("comment", "mention", "review")


def tag_sender(message: InboxMessage, name: str) -> None:
    """Put the named tag on whoever wrote ``message`` (idempotent)."""
    sender = message.sender_handle or (message.extra or {}).get("sender_id") or ""
    name = name.strip()[:40]
    if not (sender and name):
        return
    tag, _ = ContactTag.objects.get_or_create(workspace_id=message.workspace_id, name=name)
    ContactTagging.objects.get_or_create(
        tag=tag,
        social_account=message.social_account,
        sender_id=str(sender),
        defaults={"sender_name": message.sender_name or ""},
    )
