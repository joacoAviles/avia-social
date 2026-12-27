"""Smoke tests: the new automation pages render and their forms save."""

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.inbox.models import AutoReplyRule
from apps.media_library.models import YoutubeClipJob
from apps.settings_manager import automation


@pytest.fixture
def session(db):
    user = User.objects.create_superuser(email="o@example.test", password="test-only", tos_accepted_at=timezone.now())
    client = Client()
    client.force_login(user)
    ws = user.workspace_memberships.first().workspace
    return client, ws


@pytest.mark.parametrize(
    "name",
    ["automation_settings", "composer:broadcast", "composer:stories", "inbox:auto_rules", "social_accounts:connect"],
)
def test_pages_render(session, name):
    client, ws = session
    kwargs = {"workspace_id": ws.id}
    assert client.get(reverse(name, kwargs=kwargs), secure=True).status_code == 200


def test_settings_form_saves(session):
    client, ws = session
    data = {k: ("7" if automation.KINDS[k] is int else "") for k in automation.KINDS}
    data["broadcast.caption_suffix"] = "#avia"
    r = client.post(reverse("automation_settings", kwargs={"workspace_id": ws.id}), data, secure=True)
    assert r.status_code == 302
    assert automation.ws(ws.id, "broadcast.stagger_minutes") == 7
    assert automation.ws(ws.id, "broadcast.caption_suffix") == "#avia"


def test_rule_form_creates_rule(session):
    client, ws = session
    data = {
        "name": "Precios",
        "enabled": "on",
        "trigger": "comment_keyword",
        "keywords": "precio",
        "reply_body": "Te escribo por DM",
        "max_per_hour": 10,
    }
    r = client.post(reverse("inbox:auto_rules", kwargs={"workspace_id": ws.id}), data, secure=True)
    assert r.status_code == 302 and AutoReplyRule.objects.get().name == "Precios"


def test_youtube_clip_request_is_queued_and_validated(session):
    client, ws = session
    url = reverse("composer:broadcast", kwargs={"workspace_id": ws.id})
    client.post(url, {"youtube_url": "https://evil.com/x"}, secure=True)
    assert YoutubeClipJob.objects.count() == 0
    client.post(
        url,
        {"youtube_url": "https://youtu.be/abc", "start_seconds": "5", "clip_seconds": "30", "vertical": "1"},
        secure=True,
    )
    job = YoutubeClipJob.objects.get()
    assert (job.start_seconds, job.seconds, job.vertical) == (5, 30, True)


def test_autopilot_page_renders(session):
    client, ws = session
    assert client.get(reverse("composer:autopilot", kwargs={"workspace_id": ws.id}), secure=True).status_code == 200
