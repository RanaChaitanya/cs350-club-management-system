from django.db import IntegrityError, transaction
from django.utils.translation import gettext as _

from core.models import Club, Member
from core.models.choices import RoleType


class SetupError(Exception):
    """Raised when the one-time club setup cannot be completed."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def setup_club(
    *, club_name: str, user_id: str, name: str, password: str, contact_number: str = ""
) -> tuple[Club, Member]:
    """Create the club and its first manager in one transaction."""
    with transaction.atomic():
        if Club.load() is not None:
            raise SetupError(_("This club has already been set up."))

        user_id = (user_id or "").strip()
        if Member.objects.filter(user_id=user_id).exists():
            raise SetupError(_("That user ID is already taken."))

        try:
            manager = Member.objects.create_user(
                user_id=user_id,
                name=(name or "").strip(),
                password=password,
                contact_number=(contact_number or "").strip() or None,
                role=RoleType.MANAGER,
            )
            club = Club.objects.create(
                name=(club_name or "").strip(),
                created_by=manager,
            )
        except IntegrityError as exc:
            raise SetupError(_("This club has already been set up.")) from exc

    return club, manager
