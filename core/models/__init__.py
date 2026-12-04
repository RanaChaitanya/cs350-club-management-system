"""
Every data model from the repo lives in this package. One module per entity.
You can import them by "from  core.models import Item"
Every added model has to be added to the list(__all__) and imported to this file
"""

from .choices import (
    CheckInResult,
    ChecklistStage,
    InvitationStatus,
    ItemStatus,
    PhotoKind,
    RentalStatus,
    RoleType,
    WarningChannel,
)
from .club import Club
from .invitation import Invitation
from .item import Item, ItemPart
from .member import Member
from .notification import Notification
from .photo import Photo
from .rental import Rental, RentalChecklistResult
from .status_log import StatusLog
from .warning import Warning

__all__ = [
    # Models
    "Club",
    "Invitation",
    "Item",
    "ItemPart",
    "Member",
    "Notification",
    "Photo",
    "Rental",
    "RentalChecklistResult",
    "StatusLog",
    "Warning",
    # Choices
    "CheckInResult",
    "ChecklistStage",
    "InvitationStatus",
    "ItemStatus",
    "PhotoKind",
    "RentalStatus",
    "RoleType",
    "WarningChannel",
]
