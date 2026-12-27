from providers.meta_messaging import build_private_reply_payload


def test_private_reply_payload_targets_the_comment():
    assert build_private_reply_payload("c1", "hola") == {
        "recipient": {"comment_id": "c1"},
        "message": {"text": "hola"},
    }


from unittest.mock import MagicMock  # noqa: E402

from providers.facebook import FacebookProvider  # noqa: E402
from providers.instagram import InstagramProvider  # noqa: E402
from providers.instagram_login import InstagramLoginProvider  # noqa: E402


def _ok():
    return MagicMock(json=MagicMock(return_value={"message_id": "m_9", "recipient_id": "u1"}))


def _sent_json(provider):
    return provider._request.call_args.kwargs["json"], provider._request.call_args.args


def test_facebook_private_reply_goes_to_page_messages():
    provider = FacebookProvider({"client_id": "i", "client_secret": "s", "page_id": "PAGE"})
    provider._request = MagicMock(return_value=_ok())
    result = provider.send_private_reply("tok", "c1", "hola")
    body, args = _sent_json(provider)
    assert args[1].endswith("/PAGE/messages") and body["recipient"] == {"comment_id": "c1"}
    assert result.platform_message_id == "m_9"


def test_instagram_page_flow_private_reply_goes_to_page_messages():
    provider = InstagramProvider({"client_id": "i", "client_secret": "s", "page_id": "PAGE"})
    provider._request = MagicMock(return_value=_ok())
    provider.send_private_reply("tok", "c1", "hola")
    body, args = _sent_json(provider)
    assert args[1].endswith("/PAGE/messages") and body["recipient"] == {"comment_id": "c1"}


def test_instagram_login_private_reply_uses_me_messages():
    provider = InstagramLoginProvider({"client_id": "i", "client_secret": "s"})
    provider._request = MagicMock(return_value=_ok())
    provider.send_private_reply("tok", "c1", "hola")
    body, args = _sent_json(provider)
    assert args[1].endswith("/me/messages") and body["message"] == {"text": "hola"}
