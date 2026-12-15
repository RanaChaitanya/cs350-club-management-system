from datetime import timedelta

import pytest
from django.contrib.admin.sites import site
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.forms import ContactForm, MemberPasswordChangeForm, SignupForm
from accounts.services import (
    AccountActionError,
    cancel_invitation,
    invitation_status,
    issue_invitation,
    manage_member,
    register_member,
)
from core.models import Invitation, InvitationStatus, Member, Rental, RentalStatus, RoleType
from rentals.services import RentalActionError, approve_rental, request_rental

pytestmark = pytest.mark.django_db
PASSWORD = "Maple-Canoe-9274!"


def test_korean_browser_preferences_still_get_english_page_and_validation(client):
    client.cookies["django_language"] = "ko"
    response = client.post(reverse("accounts:signup"), {}, HTTP_ACCEPT_LANGUAGE="ko-KR,ko;q=0.9")

    assert response.status_code == 200
    assert b'<html lang="en">' in response.content
    assert b"novalidate" in response.content
    assert b"This field is required." in response.content
    assert 'autofocus' in str(response.context["form"]["invitation_code"])
    assert response.content.count(b"autofocus") == 1


def signup_data(code, **overrides):
    return {
        "invitation_code": code, "user_id": "new-club-member", "name": "New Member",
        "contact_number": "010-9876-1234", "password1": PASSWORD, "password2": PASSWORD,
        **overrides,
    }


def action_url(member, action):
    return reverse("accounts:member_action", args=[member.pk, action])


def expected(member):
    return {"expected_role": member.role, "expected_active": member.is_active}


def test_full_invite_signup_login_profile_logout(client, manager):
    client.force_login(manager)
    client.post(reverse("accounts:members"), {"note": "New Member"})
    invitation = Invitation.objects.get()
    client.logout()
    assert b"Sign up with an invitation" in client.get(reverse("accounts:login")).content
    response = client.post(reverse("accounts:signup"), signup_data(invitation.code))
    assert response.url == reverse("accounts:login")
    member = Member.objects.get(user_id="new-club-member")
    assert member.role == RoleType.MEMBER and member.is_active
    assert member.password != PASSWORD and member.check_password(PASSWORD)
    assert member.contact_number == "+821098761234"
    invitation.refresh_from_db()
    assert invitation.status == InvitationStatus.USED
    assert invitation.used_by == member and invitation.used_at
    response = client.post(reverse("accounts:login"), {
        "username": member.user_id, "password": PASSWORD,
    })
    assert response.status_code == 302
    response = client.post(reverse("accounts:my_page"), {
        "contact_number": "+1 (202) 555-0123", "role": RoleType.MANAGER, "user_id": "hacked",
    })
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.contact_number == "+12025550123"
    assert member.role == RoleType.MEMBER and member.user_id == "new-club-member"
    assert client.get(reverse("accounts:members")).status_code == 403
    assert client.post(reverse("accounts:logout")).status_code == 302
    assert client.get(reverse("accounts:my_page")).status_code == 302


@pytest.mark.parametrize("status,expiry,reason", [
    (InvitationStatus.USED, 1, "already been used"),
    (InvitationStatus.CANCELLED, 1, "cancelled"),
    (InvitationStatus.EXPIRED, 1, "expired"),
    (InvitationStatus.UNUSED, 0, "expired"),
    (InvitationStatus.UNUSED, -1, "expired"),
])
def test_invalid_invitation_refuses_signup(client, manager, status, expiry, reason):
    invitation = issue_invitation(actor=manager)
    invitation.status = status
    invitation.expires_at = timezone.now() + timedelta(days=expiry)
    invitation.save()
    before = Member.objects.count()
    response = client.post(reverse("accounts:signup"), signup_data(invitation.code))
    assert (
        b'class="alert alert-danger app-form-error" role="alert" tabindex="-1" autofocus'
        in response.content
    )
    assert response.content.count(b"autofocus") == 1
    assert "Sign-up couldn’t be completed".encode() in response.content
    assert b"Ask a club manager for a new code." in response.content
    assert reason in response.content.decode()
    assert Member.objects.count() == before


@pytest.mark.parametrize("overrides, error_field", [
    ({"invitation_code": ""}, "invitation_code"),
    ({"invitation_code": "CODE!"}, "invitation_code"),
    ({"invitation_code": "NONEXIST"}, None),
    ({"user_id": ""}, "user_id"),
    ({"name": ""}, "name"),
    ({"contact_number": ""}, "contact_number"),
    ({"contact_number": "abc"}, "contact_number"),
    ({"password2": "mismatch"}, "password2"),
    ({"password1": "123", "password2": "123"}, "password2"),
])
def test_invalid_signup_does_not_consume_invitation(client, manager, overrides, error_field):
    invitation = issue_invitation(actor=manager)
    response = client.post(reverse("accounts:signup"), signup_data(invitation.code, **overrides))
    assert response.status_code == 200 and response.context["form"].errors
    if error_field:
        assert f'<ul class="errorlist" id="id_{error_field}_error">'.encode() in response.content
    else:
        assert b'class="alert alert-danger app-form-error"' in response.content
        assert b"This invitation code does not exist." in response.content
    invitation.refresh_from_db()
    assert invitation.status == InvitationStatus.UNUSED
    assert Member.objects.count() == 1


def test_signup_password_mismatch_renders_inline_error(client, manager):
    invitation = issue_invitation(actor=manager)
    response = client.post(
        reverse("accounts:signup"), signup_data(invitation.code, password2="mismatch")
    )

    assert response.context["form"].has_error("password2", "password_mismatch")
    assert b'id="id_password2_error"' in response.content
    assert b'aria-invalid="true"' in response.content
    assert 'autofocus' in str(response.context["form"]["password2"])


def test_login_uses_inline_required_errors_and_alert_for_invalid_credentials(client):
    url = reverse("accounts:login")
    empty = client.post(url, {"username": "", "password": ""})
    assert b"novalidate" in empty.content
    assert b'<ul class="errorlist" id="id_username_error">' in empty.content
    assert b'<ul class="errorlist" id="id_password_error">' in empty.content
    assert empty.content.count(b"autofocus") == 1

    invalid = client.post(url, {"username": "unknown-member", "password": PASSWORD})
    assert b'class="alert alert-danger app-form-error"' in invalid.content
    assert invalid.context["form"].non_field_errors().as_data()[0].code == "invalid_login"


def test_duplicate_id_leaves_code_usable_and_role_injection_is_ignored(client, manager):
    invitation = issue_invitation(actor=manager)
    response = client.post(reverse("accounts:signup"), signup_data(
        invitation.code, user_id=manager.user_id,
    ))
    assert response.context["form"].has_error("user_id")
    invitation.refresh_from_db()
    assert invitation.status == InvitationStatus.UNUSED
    response = client.post(reverse("accounts:signup"), signup_data(
        invitation.code, role=RoleType.MANAGER, is_active=False,
    ))
    assert response.status_code == 302
    assert Member.objects.get(user_id="new-club-member").role == RoleType.MEMBER
    response = client.post(reverse("accounts:signup"), signup_data(invitation.code, user_id="next"))
    assert b"already been used" in response.content
    assert not Member.objects.filter(user_id="next").exists()


def test_duplicate_id_between_validation_and_save_rolls_back_invitation(manager, make_member):
    invitation = issue_invitation(actor=manager)
    form = SignupForm(signup_data(invitation.code))
    assert form.is_valid(), form.errors
    make_member(user_id=form.cleaned_data["user_id"])
    with pytest.raises(AccountActionError, match="already taken"):
        register_member(member=form.save(commit=False), code=invitation.code)
    invitation.refresh_from_db()
    assert invitation.status == InvitationStatus.UNUSED and invitation.used_by is None


def test_invitation_expiry_boundary_and_cancellation(client, manager):
    invitation = issue_invitation(actor=manager)
    assert invitation.expires_at == invitation.issued_at + timedelta(days=7)
    assert invitation_status(invitation, now=invitation.expires_at) == InvitationStatus.EXPIRED
    assert invitation_status(
        invitation, now=invitation.expires_at - timedelta(microseconds=1)
    ) == InvitationStatus.UNUSED
    client.force_login(manager)
    url = reverse("accounts:invitation_cancel", args=[invitation.code])
    assert client.get(url).status_code == 200
    invitation.refresh_from_db()
    assert invitation.status == InvitationStatus.UNUSED  # GET only confirms.
    assert client.post(url).status_code == 302
    invitation.refresh_from_db()
    assert invitation.status == InvitationStatus.CANCELLED
    assert client.post(url).status_code == 200  # Repeated POST is refused.


def test_used_invitation_cannot_be_cancelled_but_expired_can(manager):
    invitation = issue_invitation(actor=manager)
    invitation.status = InvitationStatus.USED
    invitation.save()
    with pytest.raises(AccountActionError, match="used invitation"):
        cancel_invitation(actor=manager, code=invitation.code)
    invitation.status = InvitationStatus.EXPIRED
    invitation.save()
    assert cancel_invitation(actor=manager, code=invitation.code).status == InvitationStatus.CANCELLED


def test_lists_statuses_search_filters_and_pagination(client, manager, make_member):
    member = make_member(name="Find This", is_active=False)
    invitation = issue_invitation(actor=manager, note="<script>alert(1)</script>")
    invitation.expires_at = timezone.now() - timedelta(seconds=1)
    invitation.save()
    client.force_login(manager)
    response = client.get(reverse("accounts:members"), {"q": "Find", "state": "all"})
    assert list(response.context["member_page"]) == [member]
    assert response.context["invitation_page"][0].effective_status == InvitationStatus.EXPIRED
    assert b"&lt;script&gt;" in response.content and b"<script>alert(1)</script>" not in response.content
    assert list(client.get(reverse("accounts:members"), {"q": "Find"}).context["member_page"]) == []
    for _ in range(21):
        make_member()
        issue_invitation(actor=manager)
    response = client.get(reverse("accounts:members"))
    assert len(response.context["member_page"]) == 20
    assert len(response.context["invitation_page"]) == 20
    assert b"invitations_page=2" in response.content and b"members_page=2" in response.content
    response = client.get(reverse("accounts:members"), {"members_page": 2, "invitations_page": 2})
    assert len(response.context["member_page"]) == 2
    assert len(response.context["invitation_page"]) == 2


def test_grant_and_revoke_take_effect_in_existing_session(client, manager, member):
    other = Client()
    other.force_login(member)
    client.force_login(manager)
    url = action_url(member, "grant")
    assert client.get(url).status_code == 200
    member.refresh_from_db()
    assert member.role == RoleType.MEMBER
    assert client.post(url, expected(member)).status_code == 302
    member.refresh_from_db()
    assert member.role == RoleType.MANAGER
    assert other.get(reverse("accounts:members")).status_code == 200
    assert client.post(action_url(member, "revoke"), expected(member)).status_code == 302
    assert other.get(reverse("accounts:members")).status_code == 403


@pytest.mark.parametrize("action", ["grant", "revoke", "deactivate"])
def test_cannot_change_own_account_or_remove_only_manager(client, manager, action):
    client.force_login(manager)
    response = client.post(action_url(manager, action), expected(manager))
    assert b"Ask another manager" in response.content
    manager.refresh_from_db()
    assert manager.is_active and manager.role == RoleType.MANAGER


def test_stale_confirmation_and_inactive_account_are_refused(client, manager, member):
    client.force_login(manager)
    old = expected(member)
    Member.objects.filter(pk=member.pk).update(role=RoleType.MANAGER)
    response = client.post(action_url(member, "deactivate"), old)
    assert b"account changed" in response.content
    member.refresh_from_db()
    assert member.is_active
    Member.objects.filter(pk=member.pk).update(is_active=False)
    member.refresh_from_db()
    response = client.post(action_url(member, "revoke"), expected(member))
    assert b"already deactivated" in response.content


@pytest.mark.parametrize("status", [RentalStatus.APPROVED, RentalStatus.ON_LOAN, RentalStatus.RETURN_REQUESTED])
def test_active_rental_blocks_deactivation(client, manager, member, item, status):
    Rental.objects.create(member=member, item=item, status=status)
    client.force_login(manager)
    response = client.post(action_url(member, "deactivate"), expected(member))
    assert b"Close or revoke the active rental" in response.content
    member.refresh_from_db()
    assert member.is_active and member.deactivated_at is None


@pytest.mark.parametrize("status", [RentalStatus.REQUESTED, RentalStatus.RETURNED, RentalStatus.LOST])
def test_deactivation_keeps_history_and_blocks_login_and_existing_session(client, manager, member, item, status):
    rental = Rental.objects.create(member=member, item=item, status=status)
    other = Client()
    other.force_login(member)
    client.force_login(manager)
    assert client.post(action_url(member, "deactivate"), expected(member)).status_code == 302
    member.refresh_from_db()
    assert not member.is_active and member.deactivated_at
    assert Rental.objects.get(pk=rental.pk).member_id == member.pk
    assert other.get(reverse("accounts:my_page")).status_code == 302
    assert not other.login(username=member.user_id, password="Original-River-418!")
    with pytest.raises(RentalActionError, match="Deactivated"):
        request_rental(member=member, item_id=item.pk)
    if status == RentalStatus.REQUESTED:
        with pytest.raises(RentalActionError, match="deactivated"):
            approve_rental(rental_id=rental.pk, manager=manager)
        rental.refresh_from_db()
        assert rental.status == RentalStatus.REQUESTED


def test_account_actions_recheck_actor_permissions(manager, member):
    Member.objects.filter(pk=manager.pk).update(role=RoleType.MEMBER)
    with pytest.raises(PermissionDenied):
        manage_member(actor=manager, member_id=member.pk, action="grant", **expected(member))
    with pytest.raises(PermissionDenied):
        issue_invitation(actor=manager)


def test_manager_actions_require_permission_and_csrf(client, manager, member):
    invitation = issue_invitation(actor=manager)
    urls = [
        reverse("accounts:members"), action_url(manager, "revoke"),
        reverse("accounts:invitation_cancel", args=[invitation.code]),
    ]
    for url in urls:
        assert client.get(url).status_code == 302
        assert client.post(url).status_code == 302
    client.force_login(member)
    for url in urls:
        assert client.get(url).status_code == 403
        assert client.post(url).status_code == 403
    csrf = Client(enforce_csrf_checks=True)
    csrf.force_login(manager)
    for url in [*urls, reverse("accounts:my_page"), reverse("accounts:password_change")]:
        assert csrf.post(url).status_code == 403
    csrf.logout()
    assert csrf.post(reverse("accounts:signup")).status_code == 403


def test_password_change_checks_old_password_and_invalidates_other_sessions(client, member):
    other = Client()
    client.force_login(member)
    other.force_login(member)
    url = reverse("accounts:password_change")
    data = {"old_password": "wrong", "new_password1": PASSWORD, "new_password2": PASSWORD}
    assert client.post(url, data).context["form"].has_error("old_password")
    data["old_password"] = "Original-River-418!"
    mismatch = client.post(url, {**data, "new_password2": "mismatch"})
    assert mismatch.context["form"].has_error("new_password2", "password_mismatch")
    assert b'id="id_new_password2_error"' in mismatch.content
    assert b'aria-invalid="true"' in mismatch.content
    assert 'autofocus' in str(mismatch.context["form"]["new_password2"])
    assert mismatch.content.count(b"autofocus") == 1
    assert client.post(url, data).status_code == 302
    member.refresh_from_db()
    assert member.check_password(PASSWORD)
    assert client.get(reverse("accounts:my_page")).status_code == 200
    assert other.get(reverse("accounts:my_page")).status_code == 302
    client.logout()
    assert not client.login(username=member.user_id, password="Original-River-418!")
    assert client.login(username=member.user_id, password=PASSWORD)


def test_password_and_contact_saves_preserve_concurrent_account_changes(client, member, monkeypatch):
    form = MemberPasswordChangeForm(member, data={
        "old_password": "Original-River-418!", "new_password1": PASSWORD, "new_password2": PASSWORD,
    })
    assert form.is_valid(), form.errors
    Member.objects.filter(pk=member.pk).update(role=RoleType.MANAGER, is_active=False)
    form.save()
    member.refresh_from_db()
    assert member.role == RoleType.MANAGER and not member.is_active
    Member.objects.filter(pk=member.pk).update(is_active=True)
    member.refresh_from_db()
    client.force_login(member)
    assert client.post(reverse("accounts:my_page"), {"contact_number": ""}).status_code == 200
    original_save = ContactForm.save

    def save_during_deactivation(form, **kwargs):
        result = original_save(form, **kwargs)
        Member.objects.filter(pk=member.pk).update(role=RoleType.MEMBER, is_active=False)
        return result

    monkeypatch.setattr(ContactForm, "save", save_during_deactivation)
    response = client.post(reverse("accounts:my_page"), {"contact_number": "010-2345-1111"})
    assert response.status_code == 302
    member.refresh_from_db()
    assert member.contact_number == "+821023451111"
    assert member.role == RoleType.MEMBER and not member.is_active


@pytest.mark.parametrize("number", ["abc", "010-123", "+999123456789", "+1 200 555 0123"])
def test_contact_update_rejects_invalid_numbers_and_preserves_saved_number(client, member, number):
    client.force_login(member)
    old_number = member.contact_number

    response = client.post(reverse("accounts:my_page"), {"contact_number": number})

    assert response.status_code == 200
    assert response.context["form"].has_error("contact_number", "invalid")
    assert b'aria-invalid="true"' in response.content
    assert b'id="id_contact_number_error"' in response.content
    assert 'autofocus' in str(response.context["form"]["contact_number"])
    member.refresh_from_db()
    assert member.contact_number == old_number


def test_another_manager_can_be_deactivated_without_removing_final_manager(client, manager, make_member):
    second = make_member(role=RoleType.MANAGER)
    client.force_login(manager)
    assert client.post(action_url(second, "deactivate"), expected(second)).status_code == 302
    second.refresh_from_db()
    assert not second.is_active
    assert Member.objects.filter(role=RoleType.MANAGER, is_active=True).count() == 1


def test_admin_is_read_only_and_bootstrap_creates_manager(client, manager, member):
    client.force_login(manager)
    assert client.get(reverse("admin:core_member_change", args=[member.pk])).status_code == 200
    assert client.post(reverse("admin:core_member_change", args=[member.pk]), {"role": "Manager"}).status_code == 403
    assert client.post(reverse("admin:core_member_delete", args=[member.pk])).status_code == 403
    assert client.get(reverse("admin:core_member_add")).status_code == 403
    assert site._registry[Member].actions is None
    assert Member.objects.create_superuser("first-manager", "First", PASSWORD).role == RoleType.MANAGER


def test_authenticated_signup_redirect_and_unknown_action(client, manager, member):
    client.force_login(manager)
    assert client.get(reverse("accounts:signup")).url == reverse("accounts:my_page")
    assert client.post(action_url(member, "delete"), expected(member)).status_code == 404
