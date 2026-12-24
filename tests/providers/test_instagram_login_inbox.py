"""Instagram Login inbox: the Conversations edge must name its platform."""

from unittest.mock import Mock, patch

from providers.instagram_login import API_BASE, InstagramLoginProvider


def _provider():
    return InstagramLoginProvider({"client_id": "app", "client_secret": "secret", "ig_user_id": "111"})


def test_dm_poll_sends_platform_instagram():
    provider = _provider()
    reply = Mock(json=lambda: {"data": []})
    with patch.object(provider, "_request", return_value=reply) as request:
        provider._fetch_direct_messages("token")
    args, kwargs = request.call_args
    assert args == ("GET", f"{API_BASE}/me/conversations")
    assert kwargs["params"]["platform"] == "instagram"


def test_dm_poll_skips_own_messages_and_keeps_sender_id():
    provider = _provider()
    body = {
        "data": [
            {
                "id": "c1",
                "messages": {
                    "data": [
                        {
                            "id": "m1",
                            "message": "hola",
                            "from": {"id": "222"},
                            "created_time": "2026-12-01T10:00:00+0000",
                        },
                        {
                            "id": "m2",
                            "message": "gracias",
                            "from": {"id": "111"},
                            "created_time": "2026-12-01T10:01:00+0000",
                        },
                    ]
                },
            }
        ]
    }
    with patch.object(provider, "_request", return_value=Mock(json=lambda: body)):
        messages = provider._fetch_direct_messages("token")
    assert [m.platform_message_id for m in messages] == ["m1"]
    assert messages[0].sender_id == "222"
    assert messages[0].extra["conversation_id"] == "c1"
