from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import Invitation, Member
from core.models.choices import InvitationStatus, RoleType


def future_datetime(days=7):
    return (timezone.localtime() + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")


def signup_payload(**overrides):
    payload = {
        "code": "ABCD2345",
        "user_id": "newbie01",
        "name": "New Member",
        "contact_number": "010-1234-5678",
        "password1": "Str0ngPass!23",
        "password2": "Str0ngPass!23",
    }
    payload.update(overrides)
    return payload


@pytest.mark.django_db
class TestInvitationIssuing:
    def test_manager_can_issue_invitation(self, client, manager):
        client.force_login(manager)
        resp = client.post(
            reverse("accounts:members"),
            {"note": "Alice", "expires_at": future_datetime()},
        )

        assert resp.status_code == 302
        invitation = Invitation.objects.get()
        assert len(invitation.code) == 8
        assert invitation.code.isalnum()
        assert invitation.issued_by == manager
        assert invitation.note == "Alice"
        assert invitation.status == InvitationStatus.UNUSED

        page = client.get(reverse("accounts:members"))
        assert invitation.code in page.content.decode()
        assert "Alice" in page.content.decode()

    def test_issue_rejects_past_expiry(self, client, manager):
        client.force_login(manager)
        resp = client.post(
            reverse("accounts:members"),
            {"note": "Old", "expires_at": future_datetime(days=-1)},
        )

        assert resp.status_code == 200
        assert "must be in the future" in resp.content.decode()
        assert not Invitation.objects.exists()

    def test_manager_can_cancel_unused_invitation(self, client, manager, make_invitation):
        invitation = make_invitation()
        client.force_login(manager)

        resp = client.post(reverse("accounts:invitation_cancel", args=[invitation.code]))

        assert resp.status_code == 302
        invitation.refresh_from_db()
        assert invitation.status == InvitationStatus.CANCELLED

    def test_used_invitation_cannot_be_cancelled(self, client, manager, member, make_invitation):
        invitation = make_invitation(status=InvitationStatus.USED, used_by=member)
        client.force_login(manager)

        resp = client.post(
            reverse("accounts:invitation_cancel", args=[invitation.code]),
            follow=True,
        )

        assert "cannot be cancelled" in resp.content.decode()
        invitation.refresh_from_db()
        assert invitation.status == InvitationStatus.USED

    def test_only_managers_reach_member_management(self, client, member, make_invitation):
        invitation = make_invitation()

        assert client.get(reverse("accounts:members")).status_code == 302

        client.force_login(member)
        assert client.get(reverse("accounts:members")).status_code == 403
        assert client.post(reverse("accounts:members"), {}).status_code == 403
        assert (
            client.post(reverse("accounts:invitation_cancel", args=[invitation.code])).status_code
            == 403
        )


@pytest.mark.django_db
class TestSignup:
    def test_signup_page_is_public(self, client):
        assert client.get(reverse("accounts:signup")).status_code == 200

    def test_valid_code_creates_member_marks_invitation_used_and_logs_in(
        self, client, make_invitation
    ):
        invitation = make_invitation()

        resp = client.post(reverse("accounts:signup"), signup_payload())

        assert resp.status_code == 302
        assert resp.url == reverse("items:list")

        created = Member.objects.get(user_id="newbie01")
        assert created.role == RoleType.MEMBER
        assert created.name == "New Member"
        assert created.contact_number == "010-1234-5678"
        assert created.check_password("Str0ngPass!23")

        invitation.refresh_from_db()
        assert invitation.status == InvitationStatus.USED
        assert invitation.used_by == created
        assert invitation.used_at is not None

        assert client.get(reverse("accounts:my_page")).status_code == 200

    def test_invalid_code_creates_nothing(self, client):
        resp = client.post(reverse("accounts:signup"), signup_payload(code="ZZZZ9999"))

        assert resp.status_code == 200
        assert "not valid" in resp.content.decode()
        assert not Member.objects.filter(user_id="newbie01").exists()

    def test_used_code_is_rejected(self, client, member, make_invitation):
        make_invitation(status=InvitationStatus.USED, used_by=member)

        resp = client.post(reverse("accounts:signup"), signup_payload())

        assert resp.status_code == 200
        assert "already been used" in resp.content.decode()
        assert not Member.objects.filter(user_id="newbie01").exists()

    def test_expired_code_is_rejected_and_marked_expired(self, client, make_invitation):
        invitation = make_invitation(expires_in_days=-1)

        resp = client.post(reverse("accounts:signup"), signup_payload())

        assert resp.status_code == 200
        assert "has expired" in resp.content.decode()
        invitation.refresh_from_db()
        assert invitation.status == InvitationStatus.EXPIRED
        assert not Member.objects.filter(user_id="newbie01").exists()

    def test_cancelled_code_is_rejected(self, client, make_invitation):
        make_invitation(status=InvitationStatus.CANCELLED)

        resp = client.post(reverse("accounts:signup"), signup_payload())

        assert resp.status_code == 200
        assert "has been cancelled" in resp.content.decode()
        assert not Member.objects.filter(user_id="newbie01").exists()

    def test_existing_user_id_is_rejected(self, client, member, make_invitation):
        make_invitation()

        resp = client.post(reverse("accounts:signup"), signup_payload(user_id=member.user_id))

        assert resp.status_code == 200
        assert "already taken" in resp.content.decode()
        assert Member.objects.filter(user_id=member.user_id).count() == 1

    def test_mismatched_passwords_are_rejected(self, client, make_invitation):
        make_invitation()

        resp = client.post(reverse("accounts:signup"), signup_payload(password2="Different!23"))

        assert resp.status_code == 200
        assert "do not match" in resp.content.decode()
        assert not Member.objects.filter(user_id="newbie01").exists()
