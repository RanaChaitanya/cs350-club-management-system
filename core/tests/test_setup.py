import pytest
from django.urls import reverse

from core.models import Club, Member
from core.models.choices import RoleType


def setup_payload(**overrides):
    payload = {
        "club_name": "Han River Camera Club",
        "user_id": "manager01",
        "name": "Park Manager",
        "contact_number": "010-1234-5678",
        "password1": "Str0ngPass!23",
        "password2": "Str0ngPass!23",
    }
    payload.update(overrides)
    return payload


@pytest.fixture(autouse=True)
def fast_hashers(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.mark.django_db
class TestClubSetup:
    def test_setup_page_is_public_before_a_club_exists(self, client):
        resp = client.get(reverse("core:setup"))

        assert resp.status_code == 200
        assert "Set up your club" in resp.content.decode()

    def test_setup_creates_club_and_manager_and_logs_in(self, client):
        resp = client.post(reverse("core:setup"), setup_payload(), follow=True)

        assert resp.status_code == 200
        club = Club.load()
        assert club is not None
        assert club.name == "Han River Camera Club"

        manager = Member.objects.get(user_id="manager01")
        assert manager.role == RoleType.MANAGER
        assert manager.check_password("Str0ngPass!23")
        assert club.created_by == manager

        # The creator is logged in as the manager and the club name is shown.
        assert client.get(reverse("core:manage")).status_code == 200
        assert "Han River Camera Club" in resp.content.decode()

    def test_setup_is_closed_after_club_exists(self, client):
        Club.objects.create(name="Existing Club")

        resp = client.get(reverse("core:setup"))

        assert resp.status_code == 302
        assert resp.url == reverse("accounts:login")

    def test_duplicate_user_id_is_rejected(self, client):
        Member.objects.create_user(
            user_id="manager01",
            name="Someone",
            password="Str0ngPass!23",
        )

        resp = client.post(reverse("core:setup"), setup_payload())

        assert resp.status_code == 200
        assert "already taken" in resp.content.decode()
        assert Club.load() is None

    def test_mismatched_passwords_are_rejected(self, client):
        resp = client.post(
            reverse("core:setup"),
            setup_payload(password2="Different!23"),
        )

        assert resp.status_code == 200
        assert "do not match" in resp.content.decode()
        assert Club.load() is None
        assert not Member.objects.filter(user_id="manager01").exists()
