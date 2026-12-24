from datetime import timedelta

import pytest
from django.utils import timezone

from apps.analytics.growth import account_growth, workspace_growth
from apps.analytics.models import AccountInsightsSnapshot
from apps.social_accounts.models import SocialAccount


@pytest.fixture
def workspace(db, organization):
    from apps.workspaces.models import Workspace

    return Workspace.objects.create(name="Growth WS", organization=organization)


def _snap(acct, ago, value):
    AccountInsightsSnapshot.objects.create(
        social_account=acct, metric_key="followers", date=timezone.localdate() - timedelta(days=ago), value=value
    )


@pytest.mark.django_db
def test_growth_is_last_minus_first(workspace):
    a = SocialAccount.objects.create(
        workspace=workspace,
        platform="instagram_login",
        account_platform_id="1",
        account_name="ig",
        oauth_access_token="t",
        connection_status=SocialAccount.ConnectionStatus.CONNECTED,
    )
    _snap(a, 10, 100)
    _snap(a, 0, 130)
    g = account_growth(a, 30)
    assert (g.start, g.current, g.gained, g.pct) == (100, 130, 30, 30.0)


@pytest.mark.django_db
def test_single_snapshot_has_no_growth(workspace):
    a = SocialAccount.objects.create(
        workspace=workspace,
        platform="instagram_login",
        account_platform_id="1",
        account_name="ig",
        oauth_access_token="t",
        connection_status=SocialAccount.ConnectionStatus.CONNECTED,
    )
    _snap(a, 0, 50)
    assert account_growth(a, 30).gained is None


@pytest.mark.django_db
def test_workspace_totals_sum_platforms(workspace):
    for i, (plat, start, end) in enumerate([("instagram_login", 100, 110), ("facebook", 200, 190)]):
        a = SocialAccount.objects.create(
            workspace=workspace,
            platform=plat,
            account_platform_id=str(i),
            account_name=plat,
            oauth_access_token="t",
            connection_status=SocialAccount.ConnectionStatus.CONNECTED,
        )
        _snap(a, 5, start)
        _snap(a, 0, end)
    _, platforms, total = workspace_growth(workspace, 30)
    assert platforms["facebook"]["gained"] == -10
    assert total == {"current": 300, "gained": 0, "tracked": 2}


@pytest.mark.django_db
def test_summary_adds_networks_and_recomputes_engagement(workspace, monkeypatch):
    from apps.analytics import summary

    accts = []
    for i, plat in enumerate(["instagram_login", "facebook"]):
        accts.append(
            SocialAccount.objects.create(
                workspace=workspace,
                platform=plat,
                account_platform_id=str(i),
                account_name=plat,
                oauth_access_token="t",
                connection_status=SocialAccount.ConnectionStatus.CONNECTED,
            )
        )
    data = {
        accts[0].id: {"views": (1000, 500), "likes": (50, 20), "comments": (10, 5)},
        accts[1].id: {"views": (1000, 1000), "likes": (30, 40), "shares": (10, 10)},
    }
    monkeypatch.setattr(summary, "_account_values", lambda a, d: data[a.id])
    total, platforms, rows, failed = summary.build_summary(workspace, 30)
    assert total.current["views"] == 2000 and total.previous["views"] == 1500
    assert total.delta("views") == 33.3
    assert total.current["likes"] == 80
    assert total.engagement == 5.0  # (80+10+10) / 2000
    assert len(platforms) == 2 and failed == []


@pytest.mark.django_db
def test_summary_page_renders(client, workspace, org_owner, monkeypatch):
    from apps.analytics import summary
    from apps.members.models import WorkspaceMembership

    WorkspaceMembership.objects.create(
        user=org_owner, workspace=workspace, workspace_role=WorkspaceMembership.WorkspaceRole.OWNER
    )
    SocialAccount.objects.create(
        workspace=workspace,
        platform="instagram_login",
        account_platform_id="1",
        account_name="ig",
        oauth_access_token="t",
        connection_status=SocialAccount.ConnectionStatus.CONNECTED,
    )
    monkeypatch.setattr(summary, "_account_values", lambda a, d: {"views": (10, 5)})
    client.force_login(org_owner)
    r = client.get(f"/workspace/{workspace.id}/analytics/summary/")
    assert r.status_code == 200 and b"Todas las redes" in r.content and b"Por cuenta" in r.content
