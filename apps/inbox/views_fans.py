"""Fans, new contacts and the single comments list."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from apps.members.decorators import require_permission
from apps.social_accounts.models import SocialAccount

from . import fans as fans_service
from . import services as inbox_services
from .models import InboxMessage
from .views import _get_workspace, logger

PERIODS = (7, 30, 90)


def _period(request, default):
    try:
        value = int(request.GET.get("days", default))
    except (TypeError, ValueError):
        return default
    return value if value in PERIODS else default


@login_required
@require_permission("use_inbox")
def fans_page(request, workspace_id):
    """Top fans plus the people who wrote for the first time this week."""
    workspace = _get_workspace(request, workspace_id)
    platform = request.GET.get("platform") or None
    days = _period(request, 90)
    new_days = 7
    new_people = fans_service.new_contacts(workspace, days=new_days, platform=platform)
    for person in new_people:
        person.suggested = fans_service.greeting_text(person.name, next(iter(person.accounts), ""))
    context = {
        "workspace": workspace,
        "top_fans": fans_service.top_fans(workspace, days=days, platform=platform),
        "new_contacts": new_people,
        "days": days,
        "new_days": new_days,
        "periods": PERIODS,
        "platform": platform or "",
        "platforms": sorted(
            SocialAccount.objects.filter(workspace=workspace).values_list("platform", flat=True).distinct()
        ),
    }
    return render(request, "inbox/fans.html", context)


@login_required
@require_permission("reply_from_inbox")
@require_POST
def greet_contact(request, workspace_id, message_id):
    """Send a welcome message as a reply to the person's first message."""
    workspace = _get_workspace(request, workspace_id)
    message = get_object_or_404(InboxMessage, id=message_id, workspace=workspace)
    body = (request.POST.get("body") or "").strip()
    if not body:
        return HttpResponse("Escribe un mensaje.", status=400)
    try:
        inbox_services.send_reply(message=message, body=body, author=request.user, origin="web_inbox")
    except Exception as exc:
        logger.warning("Greeting failed: message_id=%s error_type=%s", message.id, type(exc).__name__)
        return HttpResponse(inbox_services.reply_failure_reason(exc), status=200, headers={"HX-Reply-Failed": "1"})
    return HttpResponse("✓ Saludo enviado")
