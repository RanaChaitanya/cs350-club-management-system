from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import Invitation, InvitationStatus, Member, RoleType

pytestmark = pytest.mark.django_db


@pytest.fixture
def manager():
    return Member.objects.create_user(
        user_id="invite-manager",
        name="Invite Manager",
        password="manager-test-password",
        role=RoleType.MANAGER,
    )


def test_manager_issues_code_without_overwriting_a_collision(client, manager, monkeypatch):
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    codes = iter(["EXISTING", "ABCD1234"])
    monkeypatch.setattr("accounts.services.get_random_string", lambda length, alphabet: next(codes))
    existing = Invitation.objects.create(
        code="EXISTING", issued_by=manager, note="Earlier invite", expires_at=now + timedelta(days=1)
    )
    url = reverse("accounts:members")
    client.force_login(manager)

    response = client.post(url, {"note": "  Alex  "}, follow=True)

    assert response.redirect_chain == [(url, 302)]
    assert b"ABCD1234" in response.content
    invitation = Invitation.objects.get(code="ABCD1234")
    assert invitation.issued_by == manager
    assert invitation.note == "Alex"
    assert invitation.expires_at == invitation.issued_at + timedelta(days=7)
    assert invitation.status == InvitationStatus.UNUSED
    existing.refresh_from_db()
    assert existing.note == "Earlier invite"
    assert existing.expires_at == now + timedelta(days=1)


def test_invitation_issuance_requires_a_manager_and_csrf(client, manager):
    url = reverse("accounts:members")
    assert client.post(url, {}).status_code == 302

    member = Member.objects.create_user(
        user_id="invite-member", name="Invite Member", password="member-test-password"
    )
    client.force_login(member)
    assert client.post(url, {}).status_code == 403

    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(manager)
    assert csrf_client.post(url, {}).status_code == 403
    assert not Invitation.objects.exists()


def test_invitation_note_is_optional_and_limited_to_100_characters(client, manager):
    url = reverse("accounts:members")
    client.force_login(manager)

    invalid = client.post(url, {"note": "x" * 101})
    assert invalid.context["form"].has_error("note", "max_length")
    assert not Invitation.objects.exists()

    assert client.post(url, {}).status_code == 302
    invitation = Invitation.objects.get()
    assert invitation.note == ""
    assert len(invitation.code) == 8
    assert invitation.code.isascii() and invitation.code.isalnum()
