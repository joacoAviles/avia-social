import pytest
from allauth.socialaccount.models import SocialAccount

from apps.accounts.models import User


@pytest.mark.django_db
def test_picture_url_falls_back_to_google_photo():
    user = User.objects.create_user(email="a@b.cl", password="x")
    assert user.picture_url == ""
    SocialAccount.objects.create(user=user, provider="google", uid="1", extra_data={"picture": "https://g/p.jpg"})
    assert user.picture_url == "https://g/p.jpg"
