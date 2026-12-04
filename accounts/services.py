import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import Invitation, Member
from core.models.choices import InvitationStatus, RoleType
from core.permissions import user_is_manager

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
MAX_CODE_ATTEMPTS = 20


class InvitationError(Exception):
    """Domain validation or state-transition error for invitation operations."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def _require_manager(actor) -> None:
    if not actor or not getattr(actor, "is_active", False) or not user_is_manager(actor):
        raise InvitationError(_("Only club managers can perform this action."))


def generate_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def issue_invitation(*, manager, expires_at, note: str = "") -> Invitation:
    """Create a single-use invitation code. Only active managers may issue one."""
    _require_manager(manager)

    if expires_at <= timezone.now():
        raise InvitationError(_("The expiry date must be in the future."))

    note = (note or "").strip()[:100]
    for _attempt in range(MAX_CODE_ATTEMPTS):
        try:
            return Invitation.objects.create(
                code=generate_code(),
                issued_by=manager,
                note=note or None,
                expires_at=expires_at,
            )
        except IntegrityError:
            continue

    raise InvitationError(_("Could not allocate an invitation code. Please try again."))


def cancel_invitation(*, manager, code: str) -> Invitation:
    """Cancel an unused invitation. Used, expired, or already cancelled codes stay as they are."""
    _require_manager(manager)

    error = None
    with transaction.atomic():
        try:
            invitation = Invitation.objects.select_for_update().get(code=code)
        except Invitation.DoesNotExist as exc:
            raise InvitationError(_("That invitation does not exist.")) from exc

        if invitation.status == InvitationStatus.USED:
            error = _("Used invitations cannot be cancelled.")
        elif invitation.status == InvitationStatus.CANCELLED:
            error = _("That invitation is already cancelled.")
        elif (
            invitation.status == InvitationStatus.EXPIRED
            or invitation.expires_at <= timezone.now()
        ):
            invitation.status = InvitationStatus.EXPIRED
            invitation.save(update_fields=["status"])
            error = _("Expired invitations cannot be cancelled.")
        else:
            invitation.status = InvitationStatus.CANCELLED
            invitation.save(update_fields=["status"])
            return invitation

    raise InvitationError(error)


def redeem_invitation(
    *, code: str, user_id: str, name: str, password: str, contact_number: str = ""
) -> Member:
    """Create a member from an unused invitation code and mark the invitation used."""
    code = (code or "").strip().upper()
    user_id = (user_id or "").strip()

    error = None
    with transaction.atomic():
        try:
            invitation = Invitation.objects.select_for_update().get(code=code)
        except Invitation.DoesNotExist as exc:
            raise InvitationError(_("That invitation code is not valid.")) from exc

        now = timezone.now()
        if invitation.status == InvitationStatus.UNUSED and invitation.expires_at <= now:
            invitation.status = InvitationStatus.EXPIRED
            invitation.save(update_fields=["status"])

        if invitation.status == InvitationStatus.USED:
            error = _("That invitation has already been used.")
        elif invitation.status == InvitationStatus.CANCELLED:
            error = _("That invitation has been cancelled.")
        elif invitation.status == InvitationStatus.EXPIRED:
            error = _("That invitation has expired.")
        elif Member.objects.filter(user_id=user_id).exists():
            error = _("That user ID is already taken.")
        else:
            try:
                member = Member.objects.create_user(
                    user_id=user_id,
                    name=name.strip(),
                    password=password,
                    contact_number=(contact_number or "").strip() or None,
                    role=RoleType.MEMBER,
                )
            except IntegrityError:
                error = _("That user ID is already taken.")
            else:
                invitation.status = InvitationStatus.USED
                invitation.used_by = member
                invitation.used_at = now
                invitation.save(update_fields=["status", "used_by", "used_at"])
                return member

    raise InvitationError(error)
