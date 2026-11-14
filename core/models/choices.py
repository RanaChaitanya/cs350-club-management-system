from django.db import models


class RoleType(models.TextChoices):
    MEMBER = "Member", "Member"
    MANAGER = "Manager", "Manager"


class ItemStatus(models.TextChoices):
    AVAILABLE = "Available", "Available"
    AWAITING_HANDOVER = "Awaiting Handover", "Awaiting Handover"
    ON_LOAN = "On Loan", "On Loan"
    AWAITING_CHECKIN = "Awaiting Check-in", "Awaiting Check-in"
    UNAVAILABLE = "Unavailable", "Unavailable"


class RentalStatus(models.TextChoices):
    REQUESTED = "Requested", "Requested"
    APPROVED = "Approved", "Approved"
    ON_LOAN = "On Loan", "On Loan"
    RETURN_REQUESTED = "Return Requested", "Return Requested"
    REJECTED = "Rejected", "Rejected"
    CANCELLED = "Cancelled", "Cancelled"
    APPROVAL_REVOKED = "Approval Revoked", "Approval Revoked"
    PICKUP_EXPIRED = "Pickup Expired", "Pickup Expired"
    RETURNED = "Returned", "Returned"
    LOST = "Lost", "Lost"


class PhotoKind(models.TextChoices):
    REGISTRATION = "Registration", "Registration"
    HANDOVER = "Handover", "Handover"
    RETURN_REQUEST = "Return Request", "Return Request"
    CHECK_IN = "Check-in", "Check-in"


class ChecklistStage(models.TextChoices):
    HANDOVER = "Handover", "Handover"
    CHECK_IN = "Check-in", "Check-in"


class CheckInResult(models.TextChoices):
    OK = "OK", "OK"
    DAMAGED_OR_MISSING = "Damaged or missing", "Damaged or missing"


class InvitationStatus(models.TextChoices):
    UNUSED = "Unused", "Unused"
    USED = "Used", "Used"
    EXPIRED = "Expired", "Expired"
    CANCELLED = "Cancelled", "Cancelled"


class WarningChannel(models.TextChoices):
    IN_PERSON = "In-person", "In-person"
    PHONE = "Phone", "Phone"
