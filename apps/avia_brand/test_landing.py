import pytest
from django.contrib.auth import get_user_model


@pytest.mark.django_db
def test_home_is_public_landing_with_legal_links_and_favicon(client):
    get_user_model().objects.create_user(email="a@b.cl", password="x-long-password-1")
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "AVIA Social" in html and "TikTok" in html
    assert "/terms/" in html and "/privacy/" in html
    assert 'rel="icon"' in html


@pytest.mark.django_db
def test_login_and_legal_pages_share_the_same_icon(client):
    for url in ("/accounts/login/", "/terms/", "/privacy/", "/"):
        html = client.get(url, follow=True).content.decode()
        assert "avia-social-icon" in html, url
