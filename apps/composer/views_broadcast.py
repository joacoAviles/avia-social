"""Difundir page: upload one video and schedule it on every chosen network."""

import datetime as dt
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.media_library.models import MediaAsset
from apps.members.decorators import require_permission
from apps.settings_manager.automation import ws as ws_setting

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


def _queue_youtube_clip(request, workspace):
    from apps.media_library.models import YoutubeClipJob
    from apps.media_library.youtube_clip import is_youtube_url

    url = request.POST.get("youtube_url", "").strip()
    if not is_youtube_url(url):
        messages.error(request, "Pega un enlace de YouTube válido.")
        return redirect(request.path)

    def _int(name, default):
        try:
            return max(0, int(request.POST.get(name) or default))
        except ValueError:
            return default

    YoutubeClipJob.objects.create(
        workspace=workspace,
        requested_by=request.user,
        url=url,
        start_seconds=_int("start_seconds", 0),
        seconds=max(1, _int("clip_seconds", ws_setting(workspace.id, "youtube.clip_seconds"))),
        vertical=request.POST.get("vertical") == "1",
    )
    messages.success(request, "Clip en cola. En un par de minutos aparece en la lista de tu biblioteca.")
    return redirect(request.path)


@login_required
@require_permission("create_posts")
def broadcast_page(request, workspace_id):
    workspace = _get_workspace(request, workspace_id)
    accounts = broadcast.video_accounts(workspace)

    if request.method == "POST" and request.POST.get("youtube_url") is not None:
        return _queue_youtube_clip(request, workspace)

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
            stagger = int(request.POST.get("stagger") or ws_setting(workspace.id, "broadcast.stagger_minutes"))
        except ValueError:
            stagger = ws_setting(workspace.id, "broadcast.stagger_minutes")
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
            caption_suffix=ws_setting(workspace.id, "broadcast.caption_suffix"),
            reel_max=ws_setting(workspace.id, "broadcast.reel_max_seconds"),
            short_max=ws_setting(workspace.id, "broadcast.short_max_seconds"),
        )
        messages.success(request, f"{len(created)} publicaciones programadas. Mira el calendario.")
        return redirect(request.path)

    recent = MediaAsset.objects.filter(workspace=workspace, media_type=MediaAsset.MediaType.VIDEO).order_by(
        "-created_at"
    )[:12]
    from apps.media_library.models import YoutubeClipJob

    clip_jobs = YoutubeClipJob.objects.filter(workspace=workspace)[:5]
    default_start = (timezone.now().astimezone(ZoneInfo(TZ)) + dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    return render(
        request,
        "composer/broadcast.html",
        {
            "workspace": workspace,
            "accounts": accounts,
            "recent": recent,
            "default_start": default_start,
            "default_stagger": ws_setting(workspace.id, "broadcast.stagger_minutes"),
            "default_story": ws_setting(workspace.id, "broadcast.also_story"),
            "clip_jobs": clip_jobs,
            "clip_seconds": ws_setting(workspace.id, "youtube.clip_seconds"),
            "clip_vertical": ws_setting(workspace.id, "youtube.clip_vertical"),
        },
    )


MAX_AUTOPILOT_FILES = 14


@login_required
@require_permission("create_posts")
def autopilot_page(request, workspace_id):
    from . import autopilot, stories

    workspace = _get_workspace(request, workspace_id)
    accounts = broadcast.video_accounts(workspace)
    wid = workspace.id
    plan = problems = None
    if request.method == "POST":
        uploads = [f for f in request.FILES.getlist("files") if (f.content_type or "").startswith("video/")]
        chosen = set(request.POST.getlist("account"))
        picked = [a for a in accounts if str(a.id) in chosen]
        if not uploads or not picked:
            messages.error(request, "Sube al menos un video y elige una red.")
            return redirect(request.path)
        plan, problems = autopilot.run(
            workspace=workspace,
            author=request.user,
            uploads=uploads[:MAX_AUTOPILOT_FILES],
            accounts=picked,
            times=stories.parse_times(ws_setting(wid, "autopilot.times")),
            tz=TZ,
            stagger_minutes=ws_setting(wid, "broadcast.stagger_minutes"),
            also_story=ws_setting(wid, "broadcast.also_story"),
            caption_template=ws_setting(wid, "autopilot.caption_template"),
            caption_suffix=ws_setting(wid, "broadcast.caption_suffix"),
            cover_title=ws_setting(wid, "autopilot.cover_title"),
            reel_max=ws_setting(wid, "broadcast.reel_max_seconds"),
            short_max=ws_setting(wid, "broadcast.short_max_seconds"),
        )
    return render(
        request,
        "composer/autopilot.html",
        {
            "workspace": workspace,
            "accounts": accounts,
            "plan": plan,
            "problems": problems,
            "max_files": MAX_AUTOPILOT_FILES,
        },
    )
