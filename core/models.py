
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q, F

# ============================================================
# ENUMS / CHOICES
# ============================================================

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


# ============================================================
# 1. MEMBER
# Custom Django authentication model
# ============================================================

class MemberManager(BaseUserManager):
    def create_user(self, user_id, name, password=None, **extra_fields):
        if not user_id:
            raise ValueError("A user ID is required.")

        if not password:
            raise ValueError("A password is required.")

        user = self.model(
            user_id=user_id,
            name=name,
            **extra_fields
        )
        user.set_password(password)
        user.save(using=self._db)
        return user


class Member(AbstractBaseUser):
    id = models.BigAutoField(primary_key=True)

    user_id = models.CharField(max_length=50, unique=True)
    password = models.CharField(
        max_length=255,
        db_column="password_hash"
    )

    # AbstractBaseUser normally creates last_login.
    # The architecture report does not include this column.
    last_login = None

    name = models.CharField(max_length=100)
    contact_number = models.CharField(
        max_length=20,
        null=True,
        blank=True
    )

    role = models.CharField(
        max_length=20,
        choices=RoleType.choices,
        default=RoleType.MEMBER
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)

    objects = MemberManager()

    USERNAME_FIELD = "user_id"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        db_table = "member"
        constraints = [
        models.CheckConstraint(
            condition=Q(role__in=RoleType.values),
            name="ck_member_role",
        ),
        ]

    def __str__(self):
        return self.user_id

    @property
    def is_staff(self):
        return self.role == RoleType.MANAGER


# ============================================================
# 2. INVITATION
# ============================================================

class Invitation(models.Model):
    code = models.CharField(max_length=8, primary_key=True)

    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="issued_invitations"
    )

    note = models.CharField(max_length=100, null=True, blank=True)

    issued_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    status = models.CharField(
        max_length=20,
        choices=InvitationStatus.choices,
        default=InvitationStatus.UNUSED
    )

    used_by = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="used_invitation",
        null=True,
        blank=True
    )

    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "invitation"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=InvitationStatus.values),
                name="ck_invitation_status"
            )
        ]

    def __str__(self):
        return self.code


# ============================================================
# 3. ITEM
# ============================================================

class Item(models.Model):
    id = models.BigAutoField(primary_key=True)

    unique_number = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=50)

    status = models.CharField(
        max_length=30,
        choices=ItemStatus.choices,
        default=ItemStatus.AVAILABLE
    )

    storage_location = models.CharField(
        max_length=255,
        null=True,
        blank=True
    )

    condition_note = models.TextField(null=True, blank=True)
    unavailable_reason = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "item"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=ItemStatus.values),
                name="ck_item_status"
            )
        ]

    def __str__(self):
        return f"{self.unique_number} - {self.name}"


# ============================================================
# 4. ITEM PART
# ============================================================

class ItemPart(models.Model):
    id = models.BigAutoField(primary_key=True)

    item = models.ForeignKey(
        Item,
        on_delete=models.CASCADE,
        related_name="parts"
    )

    name = models.CharField(max_length=100)
    quantity = models.IntegerField()

    class Meta:
        db_table = "item_part"
        constraints = [
            models.UniqueConstraint(
                fields=["item", "name"],
                name="uq_item_part_name"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="ck_item_part_quantity"
            )
        ]
        indexes = [
            models.Index(fields=["item"], name="idx_item_part_item")
        ]

    def __str__(self):
        return f"{self.item.unique_number}: {self.name}"


# ============================================================
# 5. RENTAL
# ============================================================

class Rental(models.Model):
    id = models.BigAutoField(primary_key=True)

    item = models.ForeignKey(
        Item,
        on_delete=models.PROTECT,
        related_name="rentals"
    )

    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="rentals"
    )

    status = models.CharField(
        max_length=30,
        choices=RentalStatus.choices,
        default=RentalStatus.REQUESTED
    )

    purpose_note = models.TextField(null=True, blank=True)

    requested_at = models.DateTimeField(auto_now_add=True)

    approved_at = models.DateTimeField(null=True, blank=True)

    approving_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approved_rentals",
        null=True,
        blank=True
    )

    rejection_reason = models.TextField(null=True, blank=True)
    pickup_expires_at = models.DateTimeField(null=True, blank=True)

    handed_over_at = models.DateTimeField(null=True, blank=True)

    handover_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="handed_over_rentals",
        null=True,
        blank=True
    )

    due_at = models.DateTimeField(null=True, blank=True)

    return_requested_at = models.DateTimeField(null=True, blank=True)
    return_condition_note = models.TextField(null=True, blank=True)
    return_expires_at = models.DateTimeField(null=True, blank=True)

    checked_in_at = models.DateTimeField(null=True, blank=True)

    check_in_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="checked_in_rentals",
        null=True,
        blank=True
    )

    check_in_result = models.CharField(
        max_length=30,
        choices=CheckInResult.choices,
        null=True,
        blank=True
    )

    check_in_note = models.TextField(null=True, blank=True)

    is_direct_return = models.BooleanField(default=False)
    version = models.IntegerField(default=1)

    class Meta:
        db_table = "rental"

        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=RentalStatus.values),
                name="ck_rental_status"
            ),
            models.CheckConstraint(
                condition=(
                    Q(due_at__isnull=True)
                    | Q(handed_over_at__isnull=True)
                    | Q(due_at__gt=F("handed_over_at"))
                ),
                name="ck_due_date_future"
            ),
            models.CheckConstraint(
            condition=Q(version__gt=0),
            name="ck_rental_version_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(check_in_result__isnull=True)
                    | Q(check_in_result__in=CheckInResult.values)
                ),
                name="ck_rental_checkin_result",
            ),

            # An item cannot have multiple active rentals.
            models.UniqueConstraint(
                fields=["item"],
                condition=Q(
                    status__in=[
                        RentalStatus.APPROVED,
                        RentalStatus.ON_LOAN,
                        RentalStatus.RETURN_REQUESTED
                    ]
                ),
                name="uq_rental_active_item"
            )
        ]

        indexes = [
            models.Index(
                fields=["member"],
                condition=Q(
                    status__in=[
                        RentalStatus.REQUESTED,
                        RentalStatus.APPROVED,
                        RentalStatus.ON_LOAN,
                        RentalStatus.RETURN_REQUESTED
                    ]
                ),
                name="idx_rental_active_member"
            ),
            models.Index(
                fields=["pickup_expires_at"],
                condition=Q(status=RentalStatus.APPROVED),
                name="idx_rental_pickup_expiry"
            ),
            models.Index(
                fields=["return_expires_at"],
                condition=Q(status=RentalStatus.RETURN_REQUESTED),
                name="idx_rental_return_expiry"
            ),
            models.Index(
                fields=["due_at"],
                condition=Q(status=RentalStatus.ON_LOAN),
                name="idx_rental_due_at"
            )
        ]

    def __str__(self):
        return f"Rental #{self.id} - {self.item.unique_number}"


# ============================================================
# 6. RENTAL CHECKLIST RESULT
# ============================================================

class RentalChecklistResult(models.Model):
    id = models.BigAutoField(primary_key=True)

    rental = models.ForeignKey(
        Rental,
        on_delete=models.CASCADE,
        related_name="checklist_results"
    )

    stage = models.CharField(
        max_length=20,
        choices=ChecklistStage.choices
    )

    part_name = models.CharField(max_length=100)
    expected_quantity = models.IntegerField()
    is_present = models.BooleanField()
    note = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "rental_checklist_result"
        constraints = [
            models.UniqueConstraint(
                fields=["rental", "stage", "part_name"],
                name="uq_rental_checklist_part"
            ), 
            models.CheckConstraint(
                condition=Q(stage__in=ChecklistStage.values),
                name="ck_checklist_stage",
            ),
            models.CheckConstraint(
                condition=Q(expected_quantity__gt=0),
                name="ck_checklist_quantity",
            )
        ]

    def __str__(self):
        return f"Rental #{self.rental_id}: {self.part_name}"


# ============================================================
# 7. PHOTO
# ============================================================

class Photo(models.Model):
    id = models.BigAutoField(primary_key=True)

    item = models.ForeignKey(
        Item,
        on_delete=models.CASCADE,
        related_name="photos",
        null=True,
        blank=True
    )

    rental = models.ForeignKey(
        Rental,
        on_delete=models.CASCADE,
        related_name="photos",
        null=True,
        blank=True
    )

    kind = models.CharField(
        max_length=30,
        choices=PhotoKind.choices
    )

    storage_path = models.CharField(max_length=500, unique=True)
    file_size_bytes = models.IntegerField()
    mime_type = models.CharField(max_length=50)

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_photos"
    )

    uploaded_at = models.DateTimeField(auto_now_add=True)
    purged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "photo"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(item__isnull=False, rental__isnull=True)
                    | Q(item__isnull=True, rental__isnull=False)
                ),
                name="ck_photo_exclusive_arc"
            ),
            models.CheckConstraint(
                condition=Q(
                    file_size_bytes__gt=0,
                    file_size_bytes__lte=10485760,
                ),
                name="ck_photo_file_size",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=PhotoKind.values),
                name="ck_photo_kind",
            ),
            models.CheckConstraint(
                condition=Q(file_size_bytes__lte=10485760),
                name="ck_photo_max_size"
            )
        ]
        indexes = [
            models.Index(fields=["item"], name="idx_photo_item"),
            models.Index(fields=["rental"], name="idx_photo_rental")
        ]

    def __str__(self):
        return self.storage_path


# ============================================================
# 8. STATUS LOG
# ============================================================

class StatusLog(models.Model):
    class TargetType(models.TextChoices):
        ITEM = "Item", "Item"
        RENTAL = "Rental", "Rental"

    id = models.BigAutoField(primary_key=True)

    target_type = models.CharField(
        max_length=20,
        choices=TargetType.choices
    )

    # Polymorphic reference: points to either an Item or Rental.
    # This intentionally has no ForeignKey.
    target_id = models.BigIntegerField()

    previous_status = models.CharField(
        max_length=50,
        null=True,
        blank=True
    )

    new_status = models.CharField(max_length=50)

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="status_changes",
        null=True,
        blank=True
    )

    changed_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "status_log"
        constraints = [
            models.CheckConstraint(
                condition=Q(target_type__in=["Item", "Rental"]),
                name="ck_status_log_target"
            )
        ]
        indexes = [
            models.Index(
                fields=["target_type", "target_id"],
                name="idx_status_log_target"
            )
        ]

    def __str__(self):
        return f"{self.target_type} #{self.target_id}: {self.new_status}"


# ============================================================
# 9. WARNING
# PROPOSED MODEL: the report lists this entity but gives no DDL.
# Confirm these fields with your team before finalizing.
# ============================================================
class WarningChannel(models.TextChoices):
    IN_PERSON = "In-person", "In-person"
    PHONE = "Phone", "Phone"

class Warning(models.Model):
    class Channel(models.TextChoices):
        IN_PERSON = "In-person", "In-person"
        PHONE = "Phone", "Phone"

    id = models.BigAutoField(primary_key=True)

    rental = models.ForeignKey(
        Rental,
        on_delete=models.CASCADE,
        related_name="warnings"
    )

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="received_warnings"
    )

    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="issued_warnings"
    )

    channel = models.CharField(
        max_length=20,
        choices=WarningChannel.choices
    )

    class Meta:
        db_table = "warning"
        constraints = [
            models.CheckConstraint(
                condition=Q(channel__in=WarningChannel.values),
                name="ck_warning_channel",
            ),
        ] 

    def __str__(self):
        return f"Warning for rental #{self.rental_id}"


# ============================================================
# 10. NOTIFICATION
# ============================================================

class Notification(models.Model):
    id = models.BigAutoField(primary_key=True)

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications"
    )

    type = models.CharField(max_length=50)
    message = models.TextField()

    linked_rental = models.ForeignKey(
        Rental,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True
    )

    linked_item = models.ForeignKey(
        Item,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notification"

    def __str__(self):
        return f"Notification for {self.recipient.user_id}"
