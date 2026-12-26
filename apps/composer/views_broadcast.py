"""Difundir page: upload one video and schedule it on every chosen network."""

import datetime as dt
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.media_library.models import MediaAsset
from apps.members.decorators import require_permission

from . import broadcast
from .views import _get_workspace

TZ = "America/Santiago"


def _parse_start(raw: str | None) -> dt.datetime:
    zone = ZoneInfo(TZ)
    if raw:
        try:
            return dt.datetime.fromisoformat(raw).replace(tzinfo=zone)
        except ValueError:
            pass
    return timezone.now().astimezone(zone) + dt.timedelta(minutes=5)


@login_required
@require_permission("create_posts")
def broadcast_page(request, workspace_id):
    workspace = _get_workspace(request, workspace_id)
    accounts = broadcast.video_accounts(workspace)

    if request.method == "POST":
        asset = None
        upload = request.FILES.get("file")
        if upload:
            if not (upload.content_type or "").startswith("video/"):
                messages.error(request, "El archivo tiene que ser un video.")
                return redirect(request.path)
            asset = MediaAsset.objects.create(
                organization=workspace.organization,
                workspace=workspace,
                uploaded_by=request.user,
                file=upload,
                filename=upload.name,
                media_type=MediaAsset.MediaType.VIDEO,
                mime_type=upload.content_type,
                file_size=upload.size,
                source="upload",
            )
        elif request.POST.get("asset"):
            asset = MediaAsset.objects.filter(
                workspace=workspace, id=request.POST["asset"], media_type=MediaAsset.MediaType.VIDEO
            ).first()
        chosen = set(request.POST.getlist("account"))
        picked = [a for a in accounts if str(a.id) in chosen]
        if not asset or not picked:
            messages.error(request, "Sube un video y elige al menos una red.")
            return redirect(request.path)
        try:
            stagger = int(request.POST.get("stagger") or 10)
        except ValueError:
            stagger = 10
        created = broadcast.broadcast_video(
            workspace=workspace,
            author=request.user,
            asset=asset,
            accounts=picked,
            start=_parse_start(request.POST.get("start")),
            caption=request.POST.get("caption", "").strip(),
            title=request.POST.get("title", "").strip(),
            stagger_minutes=stagger,
            also_story=request.POST.get("also_story") == "1",
        )
        messages.success(request, f"{len(created)} publicaciones programadas. Mira el calendario.")
        return redirect(request.path)

    recent = MediaAsset.objects.filter(workspace=workspace, media_type=MediaAsset.MediaType.VIDEO).order_by(
        "-created_at"
    )[:12]
    default_start = (timezone.now().astimezone(ZoneInfo(TZ)) + dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    return render(
        request,
        "composer/broadcast.html",
        {"workspace": workspace, "accounts": accounts, "recent": recent, "default_start": default_start},
    )
