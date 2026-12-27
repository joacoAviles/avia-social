from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def settings_index(request):
    return render(request, "settings_manager/index.html")


@login_required
def automation_settings(request, workspace_id):
    """Edit the workspace's automation settings."""
    from django.contrib import messages
    from django.core.exceptions import PermissionDenied
    from django.shortcuts import get_object_or_404, redirect

    from apps.members.models import WorkspaceMembership
    from apps.workspaces.models import Workspace

    from . import automation

    workspace = get_object_or_404(Workspace, id=workspace_id)
    membership = WorkspaceMembership.objects.filter(user=request.user, workspace=workspace).first()
    if not membership or not membership.effective_permissions.get("manage_workspace_settings"):
        raise PermissionDenied("Necesitas permiso para cambiar la configuración.")
    if request.method == "POST":
        errors = automation.save(workspace, request.POST)
        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            messages.success(request, "Configuración guardada.")
            return redirect(request.path)
    sections = [
        (
            title,
            [
                (key, kind.__name__, label, help_text, automation.ws(workspace.id, key))
                for key, kind, label, help_text in rows
            ],
        )
        for title, rows in automation.SCHEMA
    ]
    return render(
        request,
        "settings_manager/automation.html",
        {"workspace": workspace, "sections": sections},
    )
