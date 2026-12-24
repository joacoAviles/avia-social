"""Probe Meta's inbox endpoints from the server and print what Meta really says.

    docker compose exec app python manage.py avia_dm_probe

Times the Instagram conversation listing at several page sizes and prints the
full Meta error body (and the permissions the token holds) for Facebook, which
the worker log reduces to "status=403 reason=unknown". Prints no token.
"""

import time

import httpx
from django.core.management.base import BaseCommand

from apps.publisher.engine import _resolve_publish_credentials
from apps.social_accounts.models import SocialAccount

BASE = "https://graph.facebook.com/v25.0"
TIMEOUT_SECONDS = 60


class Command(BaseCommand):
    help = "Mide y diagnostica las llamadas de mensajes a Meta (sin mostrar tokens)."

    def _get(self, url, token, **params):
        started = time.monotonic()
        try:
            response = httpx.get(url, params={**params, "access_token": token}, timeout=TIMEOUT_SECONDS)
        except httpx.TimeoutException:
            return None, "", time.monotonic() - started
        return response.status_code, response.text[:700], time.monotonic() - started

    def handle(self, *args, **options):
        for account in SocialAccount.objects.filter(platform__in=["instagram", "facebook"]):
            credentials = _resolve_publish_credentials(account, read_only=True)
            token = account.oauth_access_token
            page_id = credentials.get("page_id") or account.account_platform_id
            self.stdout.write(f"\n== {account.platform} · {account} · página {page_id}")
            status, body, took = self._get(f"{BASE}/me/permissions", token)
            self.stdout.write(f"permisos [{status}] {took:.1f}s: {body}")
            if account.platform == "instagram":
                for limit in (1, 5, 20):
                    status, body, took = self._get(
                        f"{BASE}/{page_id}/conversations", token, platform="instagram", fields="id", limit=limit
                    )
                    shown = f"TIMEOUT {TIMEOUT_SECONDS}s" if status is None else f"{status} {body[:200]}"
                    self.stdout.write(f"conversaciones limit={limit}: {took:.1f}s -> {shown}")
            else:
                status, body, took = self._get(f"{BASE}/{page_id}/conversations", token, fields="id", limit=5)
                self.stdout.write(f"conversaciones facebook: {took:.1f}s -> {status} {body}")
