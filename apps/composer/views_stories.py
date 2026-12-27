"""Stories machine page: pick memories, pick a rhythm, schedule everywhere."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.media_library.models import MediaAsset
from apps.members.decorators import require_permission
from apps.settings_manager.automation import ws as ws_setting

from . import stories
from .views import _get_workspace


@login_required
@require_permission("create_posts")
def stories_page(request, workspace_id):
    workspace = _get_workspace(request, workspace_id)
    targets = stories.story_targets(workspace)

    if request.method == "POST":
        ids = request.POST.getlist("asset")[: ws_setting(workspace.id, "stories.max_batch") or stories.MAX_BATCH]
        chosen_accounts = set(request.POST.getlist("account"))
        picked = [t for t in targets if str(t.account.id) in chosen_accounts]
        assets_by_id = {str(a.id): a for a in MediaAsset.objects.filter(workspace=workspace, id__in=ids)}
        assets = [assets_by_id[i] for i in ids if i in assets_by_id]
        if not assets or not picked:
            messages.error(request, "Elige al menos un recuerdo y una red.")
            return redirect(request.path)
        times = stories.parse_times(request.POST.get("times"))
        when = stories.slots(times, len(assets), tz="America/Santiago")
        try:
            created, skipped = stories.schedule_stories(
                workspace=workspace,
                author=request.user,
                assets=assets,
                targets=picked,
                when=when,
                caption=request.POST.get("caption", "").strip(),
                shuffle=request.POST.get("shuffle") == "1",
            )
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(request.path)
        msg = f"{len(created)} publicaciones programadas en {len({w for _, _, w in created})} horarios."
        if skipped:
            msg += f" {len(skipped)} archivos no cabían en ninguna red elegida."
        messages.success(request, msg)
        return redirect(request.path)

    candidates = stories.memory_candidates(workspace, include_used=request.GET.get("used") == "1")
    return render(
        request,
        "composer/stories.html",
        {
            "workspace": workspace,
            "targets": targets,
            "candidates": candidates,
            "default_times": ws_setting(workspace.id, "stories.times"),
            "include_used": request.GET.get("used") == "1",
            "today": timezone.localdate(),
        },
    )
