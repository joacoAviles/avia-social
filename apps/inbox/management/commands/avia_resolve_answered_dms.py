"""One-off cleanup: mark DM threads we already answered as resolved."""

from django.core.management.base import BaseCommand

from apps.inbox.models import InboxMessage
from apps.inbox.tasks import resolve_answered_dms


class Command(BaseCommand):
    help = "Resolve inbound DMs that were followed by a reply of ours in the same conversation."

    def handle(self, *args, **options):
        total = 0
        outs = InboxMessage.objects.filter(
            message_type=InboxMessage.MessageType.DM, extra__direction="out"
        ).select_related("social_account")
        seen = set()
        for msg in outs.iterator():
            key = (msg.social_account_id, (msg.extra or {}).get("conversation_id"))
            if key in seen:
                continue
            seen.add(key)
            total += resolve_answered_dms(msg.social_account, key[1])
        self.stdout.write(f"{total} mensajes marcados como respondidos en {len(seen)} conversaciones.")
