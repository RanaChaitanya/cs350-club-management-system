"""Account transitions for one independent club database.

Use these services from views so invitation use and account rules are checked
inside the same transaction as the write. No accounts are deleted here.
"""

from datetime import timedelta
from string import ascii_uppercase, digits

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.translation import gettext as _

from core.models import Invitation, InvitationStatus, Member, RentalStatus, RoleType

DEACTIVATION_BLOCKING_STATUSES = (
    RentalStatus.APPROVED,
    RentalStatus.ON_LOAN,
    RentalStatus.RETURN_REQUESTED,
)


class AccountActionError(Exception):
    """A business rule refused the action; display the message to the user."""


def _require_manager(actor):
    if not actor.is_active or actor.role != RoleType.MANAGER:
        raise PermissionDenied


def invitation_status(invitation, *, now=None):
    """Expiry is effective immediately, without needing a scheduler job."""
    now = timezone.now() if now is None else now
    if invitation.status == InvitationStatus.UNUSED and invitation.expires_at <= now:
        return InvitationStatus.EXPIRED
    return invitation.status


@transaction.atomic
def issue_invitation(*, actor, note=""):
    actor = Member.objects.select_for_update(no_key=True).get(pk=actor.pk)
    _require_manager(actor)
    note = note.strip()
    if len(note) > 100:
        raise AccountActionError(_("The invitee note must be at most 100 characters."))
    for _attempt in range(5):
        code = get_random_string(8, ascii_uppercase + digits)
        invitation, created = Invitation.objects.get_or_create(
            code=code,
            defaults={
                "issued_by": actor,
                "note": note,
                "expires_at": timezone.now() + timedelta(days=7),
            },
        )
        if created:
            # Match auto_now_add's actual timestamp, not the instant before INSERT.
            invitation.expires_at = invitation.issued_at + timedelta(days=7)
            invitation.save(update_fields=["expires_at"])
            return invitation
    raise AccountActionError(_("Could not generate an invitation code. Please try again."))


@transaction.atomic
def cancel_invitation(*, actor, code):
    actor = Member.objects.select_for_update(no_key=True).get(pk=actor.pk)
    _require_manager(actor)
    try:
        invitation = Invitation.objects.select_for_update().get(pk=code)
    except Invitation.DoesNotExist as error:
        raise AccountActionError(_("This invitation does not exist.")) from error
    if invitation.status == InvitationStatus.USED:
        raise AccountActionError(_("A used invitation cannot be cancelled."))
    if invitation.status == InvitationStatus.CANCELLED:
        raise AccountActionError(_("This invitation is already cancelled."))
    invitation.status = InvitationStatus.CANCELLED
    invitation.save(update_fields=["status"])
    return invitation


def register_member(*, member, code):
    """Save a validated, password-hashed signup form and consume its code once."""
    try:
        with transaction.atomic():
            try:
                invitation = Invitation.objects.select_for_update().get(pk=code)
            except Invitation.DoesNotExist as error:
                raise AccountActionError(
                    _("This invitation code does not exist. Check the code and try again.")
                ) from error
            now = timezone.now()
            status = invitation_status(invitation, now=now)
            if status != InvitationStatus.UNUSED:
                reasons = {
                    InvitationStatus.USED: _(
                        "This invitation code has already been used. Ask a club manager for a new code."
                    ),
                    InvitationStatus.EXPIRED: _(
                        "This invitation code has expired. Ask a club manager for a new code."
                    ),
                    InvitationStatus.CANCELLED: _(
                        "This invitation code has been cancelled. Ask a club manager for a new code."
                    ),
                }
                raise AccountActionError(reasons[status])
            member.role = RoleType.MEMBER
            member.is_active = True
            member.save(force_insert=True)
            invitation.status = InvitationStatus.USED
            invitation.used_by = member
            invitation.used_at = now
            invitation.save(update_fields=["status", "used_by", "used_at"])
            return member
    except IntegrityError as error:
        # Includes two otherwise valid forms racing to register the same user ID.
        # The surrounding transaction also rolls back invitation consumption.
        raise AccountActionError(_("That user ID is already taken. Choose another user ID.")) from error


@transaction.atomic
def manage_member(*, actor, member_id, action, expected_role, expected_active):
    # All role/deactivation operations share the current managers' row locks.
    # Order locks by PK to serialize competing changes without lock-order cycles.
    # PostgreSQL NO KEY UPDATE allows unrelated FK inserts (rentals/notifications).
    list(
        Member.objects.select_for_update(no_key=True)
        .filter(Q(role=RoleType.MANAGER, is_active=True) | Q(pk__in=[actor.pk, member_id]))
        .order_by("pk")
    )
    actor = Member.objects.get(pk=actor.pk)
    _require_manager(actor)
    try:
        member = Member.objects.get(pk=member_id)
    except Member.DoesNotExist as error:
        raise AccountActionError(_("This member no longer exists.")) from error
    if member.pk == actor.pk:
        raise AccountActionError(_("Ask another manager to change your role or deactivate you."))
    if member.role != expected_role or member.is_active != expected_active:
        raise AccountActionError(_("This account changed. Return to the member list and try again."))
    if not member.is_active:
        raise AccountActionError(_("This account is already deactivated."))
    if action not in ("grant", "revoke", "deactivate"):
        raise AccountActionError(_("Unknown member action."))
    if action == "grant":
        if member.role == RoleType.MANAGER:
            raise AccountActionError(_("This member is already a manager."))
        member.role = RoleType.MANAGER
        member.save(update_fields=["role"])
    else:
        other_manager_exists = Member.objects.filter(
            role=RoleType.MANAGER, is_active=True
        ).exclude(pk=member.pk).exists()
        if member.role == RoleType.MANAGER and not other_manager_exists:
            raise AccountActionError(_("At least one active manager must remain."))
        if action == "revoke":
            if member.role != RoleType.MANAGER:
                raise AccountActionError(_("This member is not a manager."))
            member.role = RoleType.MEMBER
            member.save(update_fields=["role"])
        else:
            # Approval takes this same member lock before creating an active rental.
            if member.rentals.filter(status__in=DEACTIVATION_BLOCKING_STATUSES).exists():
                raise AccountActionError(
                    _(
                        "This member has an Approved, On Loan, or Return Requested rental. "
                        "Close or revoke the active rental before deactivating the member."
                    )
                )
            member.is_active = False
            member.deactivated_at = timezone.now()
            member.save(update_fields=["is_active", "deactivated_at"])
    return member
