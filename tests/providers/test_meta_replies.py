"""Reply and webhook-subscription behaviour for the three Meta providers.

These cover the edges Meta actually accepts: comments answered on a comment
edge, DMs sent through the Send API addressed to a person's scoped ID, and the
HUMAN_AGENT tag once the incoming message is more than 24 hours old.
"""

from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import pytest

from providers.exceptions import APIError
from providers.facebook import FacebookProvider
from providers.instagram import InstagramProvider


def _resp(data):
    return MagicMock(json=MagicMock(return_value=data))


CREDS = {"client_id": "id", "client_secret": "secret"}


# ----------------------------------------------------------------- comments


def test_facebook_comment_reply_posts_to_the_comment_edge():
    provider = FacebookProvider({**CREDS, "page_id": "page-1"})
    provider._request = MagicMock(return_value=_resp({"id": "reply-1"}))

    result = provider.reply_to_comment("page-token", "comment-9", "Thanks!")

    assert result.platform_message_id == "reply-1"
    provider._request.assert_called_once_with(
        "POST",
        "https://graph.facebook.com/v25.0/comment-9/comments",
        access_token="page-token",
        json={"message": "Thanks!"},
    )


def test_instagram_comment_reply_posts_to_the_replies_edge():
    provider = InstagramProvider({**CREDS, "ig_user_id": "ig-1"})
    provider._request = MagicMock(return_value=_resp({"id": "reply-2"}))

    result = provider.reply_to_comment("token", "comment-9", "Thanks!")

    assert result.platform_message_id == "reply-2"
    provider._request.assert_called_once_with(
        "POST",
        "https://graph.facebook.com/v25.0/comment-9/replies",
        access_token="token",
        json={"message": "Thanks!"},
    )


# ---------------------------------------------------------------------- DMs


def test_facebook_dm_reply_uses_send_api_with_psid_recipient():
    provider = FacebookProvider({**CREDS, "page_id": "page-1"})
    provider._request = MagicMock(return_value=_resp({"message_id": "mid.1", "recipient_id": "psid-7"}))

    result = provider.reply_to_message(
        "page-token",
        "mid.incoming",
        "Hi there",
        extra={"sender_id": "psid-7"},
    )

    assert result.platform_message_id == "mid.1"
    provider._request.assert_called_once_with(
        "POST",
        "https://graph.facebook.com/v25.0/page-1/messages",
        access_token="page-token",
        json={
            "recipient": {"id": "psid-7"},
            "message": {"text": "Hi there"},
            "messaging_type": "RESPONSE",
        },
    )


def test_facebook_dm_reply_tags_human_agent_when_overdue():
    provider = FacebookProvider({**CREDS, "page_id": "page-1"})
    provider._request = MagicMock(return_value=_resp({"message_id": "mid.2"}))

    provider.reply_to_message(
        "page-token",
        "mid.incoming",
        "Sorry for the delay",
        extra={"sender_id": "psid-7"},
        human_agent=True,
    )

    payload = provider._request.call_args.kwargs["json"]
    assert payload["messaging_type"] == "MESSAGE_TAG"
    assert payload["tag"] == "HUMAN_AGENT"


@pytest.mark.parametrize(
    "extra,expected",
    [
        ({"recipient_id": "explicit"}, "explicit"),
        ({"sender": {"id": "from-webhook"}}, "from-webhook"),
        ({"from": {"id": "from-polling"}}, "from-polling"),
        ({"sender_id": "stored"}, "stored"),
        # recipient_id wins when several are present
        ({"recipient_id": "explicit", "sender_id": "stored"}, "explicit"),
    ],
)
def test_facebook_resolves_recipient_from_either_payload_shape(extra, expected):
    provider = FacebookProvider({**CREDS, "page_id": "page-1"})
    provider._request = MagicMock(return_value=_resp({"message_id": "mid"}))

    provider.reply_to_message("t", "mid.in", "hi", extra=extra)

    assert provider._request.call_args.kwargs["json"]["recipient"] == {"id": expected}


def test_facebook_dm_reply_refuses_without_a_recipient():
    provider = FacebookProvider({**CREDS, "page_id": "page-1"})
    provider._request = MagicMock()

    with pytest.raises(APIError, match="page-scoped ID"):
        provider.reply_to_message("t", "mid.in", "hi", extra={})

    provider._request.assert_not_called()


def test_instagram_via_facebook_sends_to_the_linked_page():
    provider = InstagramProvider({**CREDS, "ig_user_id": "ig-1", "page_id": "page-77"})
    provider._request = MagicMock(return_value=_resp({"message_id": "mid.out"}))

    result = provider.reply_to_message("page-token", "mid.in", "Hi", extra={"sender_id": "igsid-2"})

    assert result.platform_message_id == "mid.out"
    call = provider._request.call_args
    assert call.args == ("POST", "https://graph.facebook.com/v25.0/page-77/messages")
    assert call.kwargs["json"]["recipient"] == {"id": "igsid-2"}
    assert call.kwargs["access_token"] == "page-token"


def test_instagram_via_facebook_does_not_subscribe_to_messages():
    provider = InstagramProvider(CREDS)
    provider._request = MagicMock(return_value=_resp({"success": True}))

    provider.subscribe_webhooks("page-token", "page-77")

    fields = provider._request.call_args.kwargs["params"]["subscribed_fields"]
    assert "messages" not in fields


# ------------------------------------------------------------------ webhooks


def test_facebook_subscribes_page_to_feed_mention_and_messages():
    provider = FacebookProvider(CREDS)
    provider._request = MagicMock(
        side_effect=[
            _resp({"data": []}),
            _resp({"success": True}),
            _resp({"data": [{"id": "id", "subscribed_fields": ["feed", "mention", "messages"]}]}),
        ]
    )

    assert provider.subscribe_webhooks("page-token", "page-1") is True
    assert provider._request.call_count == 3
    call = provider._request.call_args_list[1]
    assert call.args == ("POST", "https://graph.facebook.com/v25.0/page-1/subscribed_apps")
    assert call.kwargs["access_token"] == "page-token"
    assert set(call.kwargs["params"]["subscribed_fields"].split(",")) == {"feed", "mention", "messages"}


def test_facebook_unsubscribe_deletes_the_subscription():
    provider = FacebookProvider(CREDS)
    provider._request = MagicMock(return_value=_resp({"success": True}))

    assert provider.unsubscribe_webhooks("page-token", "page-1") is True
    provider._request.assert_called_once_with(
        "DELETE",
        "https://graph.facebook.com/v25.0/page-1/subscribed_apps",
        access_token="page-token",
    )


def test_facebook_subscribe_reports_failure_without_raising():
    provider = FacebookProvider(CREDS)
    provider._request = MagicMock(return_value=_resp({"success": False}))

    assert provider.subscribe_webhooks("page-token", "page-1") is False


def test_instagram_subscribes_through_the_linked_page():
    provider = InstagramProvider(CREDS)
    provider._request = MagicMock(return_value=_resp({"success": True}))

    assert provider.subscribe_webhooks("page-token", "page-77") is True
    provider._request.assert_called_once_with(
        "POST",
        "https://graph.facebook.com/v25.0/page-77/subscribed_apps",
        access_token="page-token",
        params={"subscribed_fields": "comments,mentions"},
    )


# ------------------------------------------------- sender id survives polling


def test_facebook_polled_messages_carry_the_sender_psid():
    provider = FacebookProvider({**CREDS, "page_id": "page-1"})
    provider._request = MagicMock(
        side_effect=[
            _resp({"data": [{"id": "convo-1"}]}),
            _resp(
                {
                    "data": [
                        {
                            "id": "mid.9",
                            "message": "Hello",
                            "from": {"id": "psid-7", "name": "Marta"},
                            "created_time": "2026-08-01T10:00:00+0000",
                        }
                    ]
                }
            ),
        ]
    )

    messages = provider.get_messages("page-token")

    assert messages[0].extra["sender_id"] == "psid-7"
    assert messages[0].extra["conversation_id"] == "convo-1"


# ------------------------------------------------- shared recipient resolver


def test_resolver_ignores_a_nested_key_with_no_id():
    from providers.meta_messaging import resolve_recipient_id

    assert resolve_recipient_id({"sender": {}, "sender_id": "fallback"}) == "fallback"
    assert resolve_recipient_id({}) == ""
    assert resolve_recipient_id(None) == ""


def test_send_payload_only_carries_a_tag_when_asked():
    from providers.meta_messaging import build_send_payload

    plain = build_send_payload("psid", "hi")
    assert plain["messaging_type"] == "RESPONSE"
    assert "tag" not in plain

    tagged = build_send_payload("psid", "hi", human_agent=True)
    assert tagged["messaging_type"] == "MESSAGE_TAG"
    assert tagged["tag"] == "HUMAN_AGENT"


# ------------------------------------------- comment vs media reply edge (IG)


# ------------------------------------------- the account's own messages


def test_facebook_polling_skips_the_pages_own_replies():
    """A conversation holds both sides; our sent replies must not come back.

    Once the Send API call works, the next poll returns the Page's own message
    and would create it as a fresh inbound DM, re-notifying the team.
    """
    provider = FacebookProvider({**CREDS, "page_id": "page-1"})
    provider._request = MagicMock(
        side_effect=[
            _resp({"data": [{"id": "convo-1"}]}),
            _resp(
                {
                    "data": [
                        {
                            "id": "mid.customer",
                            "message": "Do you ship?",
                            "from": {"id": "psid-7", "name": "Marta"},
                            "created_time": "2026-08-01T10:00:00+0000",
                        },
                        {
                            "id": "mid.ours",
                            "message": "Yes we do!",
                            "from": {"id": "page-1", "name": "Northlight"},
                            "created_time": "2026-08-01T10:05:00+0000",
                        },
                    ]
                }
            ),
        ]
    )

    messages = provider.get_messages("page-token")

    assert [m.platform_message_id for m in messages] == ["mid.customer"]


# --------------------------------------------------- re-requesting permissions


def test_facebook_auth_url_rerequests_declined_permissions():
    """Without auth_type=rerequest Meta skips the dialog on a reconnect.

    A user who declined a scope could then never be asked again, and the
    connection silently lacks the ability it advertises.
    """
    provider = FacebookProvider(CREDS)
    url = provider.get_auth_url("https://studio.example/cb", "state-1")

    assert parse_qs(urlparse(url).query)["auth_type"] == ["rerequest"]


def test_instagram_auth_url_rerequests_declined_permissions():
    provider = InstagramProvider(CREDS)
    url = provider.get_auth_url("https://studio.example/cb", "state-1")

    assert parse_qs(urlparse(url).query)["auth_type"] == ["rerequest"]


# ------------------------------------------------------ granted-scope readback


def test_granted_scopes_inspect_the_token_not_me_permissions():
    """These accounts hold a *Page* token, so /me resolves to the Page, which
    has no permissions edge. debug_token reports any token's scopes."""
    provider = FacebookProvider(CREDS)
    provider._request = MagicMock(
        return_value=_resp({"data": {"is_valid": True, "scopes": ["pages_show_list", "pages_manage_posts"]}})
    )

    assert provider.get_granted_scopes("page-token") == {"pages_show_list", "pages_manage_posts"}
    provider._request.assert_called_once_with(
        "GET",
        "https://graph.facebook.com/v25.0/debug_token",
        params={"input_token": "page-token", "access_token": "id|secret"},
    )


def test_granted_scopes_need_app_credentials_to_ask():
    """debug_token requires an app token; without one the answer is unknown."""
    provider = FacebookProvider({"client_id": "id"})

    assert provider.get_granted_scopes("token") is None


def test_a_token_meta_will_not_describe_is_unknown_not_unscoped():
    """An empty set would report every scope as missing and demand a reconnect."""
    provider = FacebookProvider(CREDS)
    provider._request = MagicMock(return_value=_resp({"data": {"is_valid": False}}))

    assert provider.get_granted_scopes("token") is None


def test_a_failed_readback_is_unknown_not_empty():
    from providers.exceptions import RateLimitError

    provider = FacebookProvider(CREDS)
    provider._request = MagicMock(side_effect=RateLimitError("slow down", platform="facebook"))

    assert provider.get_granted_scopes("token") is None
