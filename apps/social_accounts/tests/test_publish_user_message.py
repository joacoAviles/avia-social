from apps.social_accounts.error_messages import friendly_publish_error, platform_user_message
from providers.exceptions import APIError

TRUNCATED = (
    'Instagram API error 400: {"error":{"message":"The aspect ratio is not supported.","code":36003,'
    '"type":"OAuthException","error_subcode":2207009,"is_transient":false,"error_user_msg":"No se puede '
    "publicar la imagen enviada con la relaci\\u00f3n de aspecto (). Env\\u00eda una imagen con una relaci\\u00f3n "
    "de aspecto v\\u00e1"
)


def test_user_message_is_lifted_from_truncated_graph_error():
    msg = platform_user_message(APIError(TRUNCATED, status_code=400))
    assert msg.startswith("No se puede publicar la imagen") and "relación" in msg


def test_rejected_publish_keeps_generic_sentence_and_adds_platform_reason():
    out = friendly_publish_error(APIError(TRUNCATED, status_code=400))
    assert out.startswith("The platform rejected this post. No se puede publicar")
    assert "OAuthException" not in out and "36003" not in out


def test_no_user_message_means_unchanged_generic_text():
    out = friendly_publish_error(APIError('Instagram API error 400: {"error":{"message":"bad"}}', status_code=400))
    assert out == "The platform rejected this post."
