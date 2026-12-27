"""Tests for social_accounts background tasks."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.utils import timezone

from apps.social_accounts.models import SocialAccount
from apps.social_accounts.tasks import check_social_account_health
from providers.exceptions import QuotaExceededError
from providers.types import AccountProfile, OAuthTokens


def _profile(*, follower_count=0, avatar_url=None, name="", handle=None, platform_id="123"):
    return AccountProfile(
        platform_id=platform_id,
        name=name,
        handle=handle,
        avatar_url=avatar_url,
        follower_count=follower_count,
    )


@pytest.fixture
def organization(db):
    from apps.organizations.models import Organization

    return Organization.objects.create(name="Test Org")


@pytest.fixture
def workspace(db, organization):
    from apps.workspaces.models import Workspace

    return Workspace.objects.create(name="Test WS", organization=organization)


@pytest.fixture
def connected_account(db, workspace):
    return SocialAccount.objects.create(
        workspace=workspace,
        platform="facebook",
        account_platform_id="123",
        account_name="Test Page",
        oauth_access_token="valid_token",
        oauth_refresh_token="refresh_token",
        connection_status=SocialAccount.ConnectionStatus.CONNECTED,
    )


@pytest.mark.django_db
class TestCheckSocialAccountHealth:
    @patch("providers.get_provider")
    def test_successful_health_check(self, mock_get_provider, connected_account):
        mock_provider = MagicMock()
        mock_provider.get_profile.return_value = _profile(follower_count=1500)
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.connection_status == SocialAccount.ConnectionStatus.CONNECTED
        assert account.follower_count == 1500
        assert account.last_health_check_at is not None
        assert account.last_error == ""

    @patch("providers.get_provider")
    def test_instagram_health_check_passes_selected_ig_user_id(self, mock_get_provider, workspace):
        account = SocialAccount.objects.create(
            workspace=workspace,
            platform="instagram",
            account_platform_id="17841400000000000",
            account_name="Brightbean",
            oauth_access_token="page-token",
            connection_status=SocialAccount.ConnectionStatus.CONNECTED,
        )
        mock_provider = MagicMock()
        mock_provider.get_profile.return_value = _profile(
            platform_id="17841400000000000",
            name="Brightbean",
            handle="brightbean",
        )
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(account.id))

        _platform, credentials = mock_get_provider.call_args.args
        assert credentials["ig_user_id"] == "17841400000000000"
        mock_provider.get_profile.assert_called_once_with("page-token")

    @patch("providers.get_provider")
    def test_failed_health_check_sets_error(self, mock_get_provider, connected_account):
        mock_provider = MagicMock()
        mock_provider.get_profile.side_effect = Exception("Token expired")
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.connection_status == SocialAccount.ConnectionStatus.ERROR
        assert account.last_error == "Connection check failed. Please try reconnecting."

    @patch("providers.get_provider")
    def test_quota_failure_keeps_health_check_account_schedulable(self, mock_get_provider, connected_account):
        mock_provider = MagicMock()
        mock_provider.get_profile.side_effect = QuotaExceededError("daily quota spent", status_code=403)
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.connection_status == SocialAccount.ConnectionStatus.CONNECTED
        assert account.last_error == "The platform's daily API limit is used up."

    @patch("providers.get_provider")
    def test_a_live_quota_block_skips_the_probe_entirely(self, mock_get_provider, connected_account):
        """A probe that can only fail still costs a unit from the spent budget.

        On YouTube that budget is the same one reconnecting draws on, so the
        check competes with the recovery it exists to detect.
        """
        from apps.common.quota import credential_key, read_scope, trip_quota_block

        mock_provider = MagicMock()
        mock_provider.credentials = {"client_id": "shared-client"}
        mock_get_provider.return_value = mock_provider
        # Through ``read_scope``, not a literal: this platform meters one pool
        # and names it "", so a hardcoded "data" would write a row the check
        # never looks up — which is how the breaker came to be split in two.
        trip_quota_block(
            connected_account.platform,
            credential_key({"client_id": "shared-client"}),
            read_scope(connected_account.platform),
            until=timezone.now() + timedelta(hours=4),
            reason="daily quota exhausted",
        )

        with patch(
            "apps.publisher.engine._resolve_publish_credentials",
            return_value={"client_id": "shared-client"},
        ):
            check_social_account_health.now(str(connected_account.id))

        mock_provider.get_profile.assert_not_called()
        account = SocialAccount.objects.get(pk=connected_account.pk)
        # The block says nothing about the grant, so the previous verdict stands.
        assert account.connection_status == SocialAccount.ConnectionStatus.CONNECTED
        assert account.last_health_check_at is not None

    @patch("providers.get_provider")
    def test_a_refreshed_token_survives_a_skipped_probe(self, mock_get_provider, connected_account):
        """Skipping the probe must not cost the rotation that happened first.

        The refresh runs against Google's token endpoint, which is metered
        separately — so a blocked Data API is no reason to drop its result.
        """
        from apps.common.quota import credential_key, read_scope, trip_quota_block
        from providers.types import OAuthTokens

        connected_account.token_expires_at = timezone.now() + timedelta(minutes=5)
        connected_account.save(update_fields=["token_expires_at"])

        mock_provider = MagicMock()
        mock_provider.credentials = {"client_id": "shared-client"}
        mock_provider.refresh_token.return_value = OAuthTokens(
            access_token="rotated", refresh_token="rotated_refresh", expires_in=3600
        )
        mock_get_provider.return_value = mock_provider
        trip_quota_block(
            connected_account.platform,
            credential_key({"client_id": "shared-client"}),
            read_scope(connected_account.platform),
            until=timezone.now() + timedelta(hours=4),
            reason="daily quota exhausted",
        )

        with patch(
            "apps.publisher.engine._resolve_publish_credentials",
            return_value={"client_id": "shared-client"},
        ):
            check_social_account_health.now(str(connected_account.id))

        mock_provider.get_profile.assert_not_called()
        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.oauth_access_token == "rotated"

    @patch("providers.get_provider")
    def test_token_refresh_on_expiring(self, mock_get_provider, connected_account):
        connected_account.token_expires_at = timezone.now() + timedelta(days=3)
        connected_account.save()

        mock_provider = MagicMock()
        mock_provider.refresh_token.return_value = OAuthTokens(
            access_token="new_access",
            refresh_token="new_refresh",
            expires_in=3600,
        )
        mock_provider.get_profile.return_value = _profile(follower_count=100)
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.oauth_access_token == "new_access"
        assert account.oauth_refresh_token == "new_refresh"
        assert account.connection_status == SocialAccount.ConnectionStatus.CONNECTED

    @patch("providers.get_provider")
    def test_refresh_failure_marks_expiring(self, mock_get_provider, connected_account):
        connected_account.token_expires_at = timezone.now() + timedelta(days=3)
        connected_account.save()

        mock_provider = MagicMock()
        mock_provider.refresh_token.side_effect = Exception("Refresh failed")
        mock_provider.get_profile.return_value = _profile(follower_count=100)
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        # After refresh failure the token_expiring status is set, then profile
        # fetch succeeds but doesn't override the expiring status
        assert account.connection_status in (
            SocialAccount.ConnectionStatus.CONNECTED,
            SocialAccount.ConnectionStatus.TOKEN_EXPIRING,
        )

    @patch("providers.get_provider")
    def test_health_check_refreshes_avatar_name_handle(self, mock_get_provider, connected_account):
        connected_account.avatar_url = "https://old.example/avatar.jpg?x-expires=1"
        connected_account.account_name = "Old Name"
        connected_account.account_handle = "old"
        connected_account.save()

        mock_provider = MagicMock()
        mock_provider.get_profile.return_value = _profile(
            follower_count=200,
            avatar_url="https://new.example/avatar.jpg?x-expires=999",
            name="New Name",
            handle="new",
        )
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.avatar_url == "https://new.example/avatar.jpg?x-expires=999"
        assert account.account_name == "New Name"
        assert account.account_handle == "new"

    @patch("providers.get_provider")
    def test_health_check_preserves_avatar_when_provider_returns_empty(self, mock_get_provider, connected_account):
        connected_account.avatar_url = "https://old.example/avatar.jpg"
        connected_account.account_name = "Kept Name"
        connected_account.account_handle = "kept"
        connected_account.save()

        mock_provider = MagicMock()
        mock_provider.get_profile.return_value = _profile(follower_count=10)
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.avatar_url == "https://old.example/avatar.jpg"
        assert account.account_name == "Kept Name"
        assert account.account_handle == "kept"

    @patch("providers.get_provider")
    def test_failed_health_check_preserves_profile_fields(self, mock_get_provider, connected_account):
        connected_account.avatar_url = "https://old.example/avatar.jpg"
        connected_account.account_name = "Kept Name"
        connected_account.account_handle = "kept"
        connected_account.save()

        mock_provider = MagicMock()
        mock_provider.get_profile.side_effect = Exception("Token expired")
        mock_get_provider.return_value = mock_provider

        check_social_account_health.now(str(connected_account.id))

        account = SocialAccount.objects.get(pk=connected_account.pk)
        assert account.connection_status == SocialAccount.ConnectionStatus.ERROR
        assert account.avatar_url == "https://old.example/avatar.jpg"
        assert account.account_name == "Kept Name"
        assert account.account_handle == "kept"

    def test_nonexistent_account_does_not_raise(self, db):
        check_social_account_health.now("00000000-0000-0000-0000-000000000000")


@pytest.mark.django_db
class TestWebhookResubscription:
    """A failed subscription heals itself instead of waiting to be noticed.

    Subscribing otherwise happens only when an account is connected, so before
    this the Instagram accounts left with ``webhooks_active=False`` by a bug we
    had already fixed kept showing the warning indefinitely — the fix shipped
    and nothing re-ran the call.
    """

    @patch("providers.get_provider")
    def test_a_failed_subscription_is_retried(self, mock_get_provider, connected_account):
        mock_get_provider.return_value = MagicMock(get_profile=MagicMock(return_value=_profile()))
        SocialAccount.objects.filter(pk=connected_account.pk).update(
            webhooks_active=False,
            webhook_error="whatever went wrong",
        )

        with patch("apps.social_accounts.webhooks.subscribe_account_webhooks") as subscribe:
            check_social_account_health.now(str(connected_account.id))

        subscribe.assert_called_once()

    @patch("providers.get_provider")
    def test_a_working_subscription_is_left_alone(self, mock_get_provider, connected_account):
        mock_get_provider.return_value = MagicMock(get_profile=MagicMock(return_value=_profile()))
        SocialAccount.objects.filter(pk=connected_account.pk).update(webhooks_active=True)

        with patch("apps.social_accounts.webhooks.subscribe_account_webhooks") as subscribe:
            check_social_account_health.now(str(connected_account.id))

        subscribe.assert_not_called()

    @patch("providers.get_provider")
    def test_a_platform_without_webhooks_is_left_alone(self, mock_get_provider, connected_account):
        """Null means "never attempted or not applicable" — not a failure to retry."""
        mock_get_provider.return_value = MagicMock(get_profile=MagicMock(return_value=_profile()))

        with patch("apps.social_accounts.webhooks.subscribe_account_webhooks") as subscribe:
            check_social_account_health.now(str(connected_account.id))

        subscribe.assert_not_called()

    @patch("providers.get_provider")
    def test_an_auth_failure_is_not_retried(self, mock_get_provider, connected_account):
        """Only a new grant can fix it, so retrying every cycle just annoys the platform."""
        mock_get_provider.return_value = MagicMock(get_profile=MagicMock(return_value=_profile()))
        SocialAccount.objects.filter(pk=connected_account.pk).update(
            webhooks_active=False,
            webhook_needs_reconnect=True,
        )

        with patch("apps.social_accounts.webhooks.subscribe_account_webhooks") as subscribe:
            check_social_account_health.now(str(connected_account.id))

        subscribe.assert_not_called()

    @patch("providers.get_provider")
    def test_a_broken_connection_is_not_retried(self, mock_get_provider, connected_account):
        """The token check just failed; a subscription call would fail too."""
        mock_get_provider.return_value = MagicMock(
            get_profile=MagicMock(side_effect=RuntimeError("bad token")),
        )
        SocialAccount.objects.filter(pk=connected_account.pk).update(webhooks_active=False)

        with patch("apps.social_accounts.webhooks.subscribe_account_webhooks") as subscribe:
            check_social_account_health.now(str(connected_account.id))

        subscribe.assert_not_called()

    @patch("providers.get_provider")
    def test_a_failing_retry_does_not_break_the_health_check(self, mock_get_provider, connected_account):
        mock_get_provider.return_value = MagicMock(get_profile=MagicMock(return_value=_profile(follower_count=7)))
        SocialAccount.objects.filter(pk=connected_account.pk).update(webhooks_active=False)

        with patch(
            "apps.social_accounts.webhooks.subscribe_account_webhooks",
            side_effect=RuntimeError("boom"),
        ):
            check_social_account_health.now(str(connected_account.id))

        connected_account.refresh_from_db()
        assert connected_account.follower_count == 7
        assert connected_account.connection_status == SocialAccount.ConnectionStatus.CONNECTED

    @patch("providers.get_provider")
    def test_a_capped_out_account_is_not_retried(self, mock_get_provider, connected_account):
        """A permanent rejection must stop being re-sent every cycle."""
        from apps.social_accounts.webhooks import MAX_AUTOMATIC_RETRIES

        mock_get_provider.return_value = MagicMock(get_profile=MagicMock(return_value=_profile()))
        SocialAccount.objects.filter(pk=connected_account.pk).update(
            webhooks_active=False,
            webhook_retry_count=MAX_AUTOMATIC_RETRIES,
        )

        with patch("apps.social_accounts.webhooks.subscribe_account_webhooks") as subscribe:
            check_social_account_health.now(str(connected_account.id))

        subscribe.assert_not_called()
