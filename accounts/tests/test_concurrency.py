"""Run these tests on the Compose PostgreSQL database, not SQLite."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection, connections

from accounts.forms import SignupForm
from accounts.services import (
    AccountActionError,
    cancel_invitation,
    issue_invitation,
    manage_member,
    register_member,
)
from core.models import InvitationStatus, Member, Rental, RentalStatus, RoleType
from rentals.services import RentalActionError, approve_rental

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def require_postgresql():
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row-level locks.")


def run_race(*actions):
    barrier = Barrier(len(actions), timeout=10)

    def run(action):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SET statement_timeout = '15s'")
            barrier.wait()
            return action()
        except (AccountActionError, PermissionDenied, RentalActionError) as error:
            return error
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(actions)) as pool:
        return list(pool.map(run, actions))


def signup_member(code, user_id):
    form = SignupForm({
        "invitation_code": code, "user_id": user_id, "name": "Race Member",
        "contact_number": "010-1234-5678",
        "password1": "River-Trail-927!", "password2": "River-Trail-927!",
    })
    assert form.is_valid(), form.errors
    return form.save(commit=False)


def test_one_invitation_allows_only_one_simultaneous_signup(manager):
    invitation = issue_invitation(actor=manager)
    first = signup_member(invitation.code, "race-first")
    second = signup_member(invitation.code, "race-second")
    results = run_race(
        lambda: register_member(member=first, code=invitation.code),
        lambda: register_member(member=second, code=invitation.code),
    )
    assert sum(isinstance(result, Member) for result in results) == 1
    assert sum(isinstance(result, AccountActionError) for result in results) == 1
    invitation.refresh_from_db()
    assert invitation.status == InvitationStatus.USED
    assert Member.objects.filter(user_id__startswith="race-").count() == 1


def test_cancellation_racing_signup_has_one_outcome(manager):
    invitation = issue_invitation(actor=manager)
    member = signup_member(invitation.code, "race-member")
    results = run_race(
        lambda: register_member(member=member, code=invitation.code),
        lambda: cancel_invitation(actor=manager, code=invitation.code),
    )
    assert sum(isinstance(result, AccountActionError) for result in results) == 1
    invitation.refresh_from_db()
    if invitation.status == InvitationStatus.USED:
        assert invitation.used_by_id == Member.objects.get(user_id="race-member").pk
    else:
        assert invitation.status == InvitationStatus.CANCELLED
        assert not Member.objects.filter(user_id="race-member").exists()


@pytest.mark.parametrize("action", ["revoke", "deactivate"])
def test_managers_cannot_remove_each_other_simultaneously(make_member, action):
    first = make_member(role=RoleType.MANAGER)
    second = make_member(role=RoleType.MANAGER)
    results = run_race(
        lambda: manage_member(
            actor=first, member_id=second.pk, action=action,
            expected_role=RoleType.MANAGER, expected_active=True,
        ),
        lambda: manage_member(
            actor=second, member_id=first.pk, action=action,
            expected_role=RoleType.MANAGER, expected_active=True,
        ),
    )
    assert sum(isinstance(result, Member) for result in results) == 1
    assert sum(isinstance(result, PermissionDenied) for result in results) == 1
    assert Member.objects.filter(role=RoleType.MANAGER, is_active=True).count() == 1


def test_approval_racing_deactivation_never_leaves_inactive_borrower(manager, member, item):
    rental = Rental.objects.create(member=member, item=item)
    results = run_race(
        lambda: approve_rental(rental_id=rental.pk, manager=manager),
        lambda: manage_member(
            actor=manager, member_id=member.pk, action="deactivate",
            expected_role=RoleType.MEMBER, expected_active=True,
        ),
    )
    assert sum(isinstance(result, (AccountActionError, RentalActionError)) for result in results) == 1
    member.refresh_from_db()
    rental.refresh_from_db()
    if rental.status == RentalStatus.APPROVED:
        assert member.is_active
    else:
        assert rental.status == RentalStatus.REQUESTED and not member.is_active
