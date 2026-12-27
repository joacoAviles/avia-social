"""The service layer refuses to schedule a post that is certain to fail.

``create_post`` and ``transition_platform_post`` are what the REST API and the
MCP tools schedule through, so a TikTok post with no video — or a Pinterest pin
with no board, which the API has no way to set — used to be accepted there and
fail at publish time, usually after the post's other platforms went out.
"""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.composer.models import PlatformPost, Post, PostMedia
from apps.composer.services import create_post, publish_blocker, transition_platform_post
from apps.media_library.models import MediaAsset
from apps.organizations.models import Organization
from apps.social_accounts.models import SocialAccount
from apps.workspaces.models import Workspace

IMAGE = {MediaAsset.MediaType.IMAGE}
VIDEO = {MediaAsset.MediaType.VIDEO}


class PublishBlockerTest(TestCase):
    def _account(self, platform):
        return SocialAccount(platform=platform)

    def test_video_only_platforms_need_a_video(self):
        for platform, name in (("tiktok", "TikTok"), ("youtube", "YouTube")):
            with self.subTest(platform=platform):
                for media in (set(), IMAGE):
                    reason = publish_blocker(self._account(platform), media_types=media)
                    assert reason.startswith(f"{name} can only publish videos")
                assert publish_blocker(self._account(platform), media_types=VIDEO) == ""


class ServiceSchedulingTest(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Org")
        self.workspace = Workspace.objects.create(organization=self.org, name="WS")
        self.tiktok = self._account("tiktok")
        self.when = timezone.now() + timedelta(hours=1)

    def _account(self, platform):
        return SocialAccount.objects.create(
            workspace=self.workspace,
            platform=platform,
            account_platform_id=f"{platform}-1",
            account_name=platform,
            connection_status=SocialAccount.ConnectionStatus.CONNECTED,
        )

    def _asset(self, media_type):
        return MediaAsset.objects.create(
            organization=self.org,
            workspace=self.workspace,
            file=f"test/{media_type}",
            filename=media_type,
            media_type=media_type,
            mime_type="video/mp4" if media_type == MediaAsset.MediaType.VIDEO else "image/jpeg",
        )

    def _create(self, account, *, status="scheduled", media=()):
        return create_post(
            workspace=self.workspace,
            social_account=account,
            caption="hi",
            media_asset_ids=[asset.id for asset in media],
            scheduled_at=self.when if status == "scheduled" else None,
            status=status,
        )

    def test_scheduling_tiktok_with_only_an_image_is_refused_and_writes_nothing(self):
        with self.assertRaisesMessage(ValueError, "TikTok can only publish videos"):
            self._create(self.tiktok, media=[self._asset(MediaAsset.MediaType.IMAGE)])

        assert not Post.objects.exists()

    def test_scheduling_tiktok_with_a_video_is_allowed(self):
        post = self._create(self.tiktok, media=[self._asset(MediaAsset.MediaType.VIDEO)])

        assert post.platform_posts.get().status == PlatformPost.Status.SCHEDULED

    def test_a_draft_may_wait_for_its_video(self):
        post = self._create(self.tiktok, status="draft")

        assert post.platform_posts.get().status == PlatformPost.Status.DRAFT

    def test_other_platforms_schedule_without_media(self):
        post = self._create(self._account("linkedin_personal"))

        assert post.platform_posts.get().status == PlatformPost.Status.SCHEDULED

    def test_scheduling_a_draft_without_a_video_is_refused(self):
        pp = self._create(self.tiktok, status="draft").platform_posts.get()

        with self.assertRaisesMessage(ValueError, "TikTok can only publish videos"):
            transition_platform_post(pp, "scheduled", scheduled_at=self.when)

        pp.refresh_from_db()
        assert pp.status == PlatformPost.Status.DRAFT

    def test_a_video_attached_after_the_draft_counts(self):
        pp = self._create(self.tiktok, status="draft").platform_posts.get()
        PostMedia.objects.create(post=pp.post, media_asset=self._asset(MediaAsset.MediaType.VIDEO))

        transition_platform_post(pp, "scheduled", scheduled_at=self.when)

        pp.refresh_from_db()
        assert pp.status == PlatformPost.Status.SCHEDULED

    def test_a_video_with_no_stored_file_does_not_count(self):
        """The publisher skips attachments with no file, so scheduling must too."""
        video = self._asset(MediaAsset.MediaType.VIDEO)
        MediaAsset.objects.filter(pk=video.pk).update(file="")
        video.refresh_from_db()

        with self.assertRaisesMessage(ValueError, "TikTok can only publish videos"):
            self._create(self.tiktok, media=[video])

    def test_scheduling_an_instagram_post_with_no_media_is_refused(self):
        with self.assertRaisesMessage(ValueError, "Instagram needs an image or a video"):
            self._create(self._account("instagram"))
