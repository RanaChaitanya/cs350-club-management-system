from django.conf import settings
from django.db import models
from django.db.models import F, Q

from .choices import CheckInResult, ChecklistStage, RentalStatus
from .item import Item


class Rental(models.Model):
    id = models.BigAutoField(primary_key=True)

    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="rentals")

    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="rentals",
    )

    status = models.CharField(
        max_length=30,
        choices=RentalStatus.choices,
        default=RentalStatus.REQUESTED,
    )

    purpose_note = models.TextField(null=True, blank=True)

    requested_at = models.DateTimeField(auto_now_add=True)

    approved_at = models.DateTimeField(null=True, blank=True)

    approving_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="approved_rentals",
        null=True,
        blank=True,
    )

    rejection_reason = models.TextField(null=True, blank=True)
    pickup_expires_at = models.DateTimeField(null=True, blank=True)

    handed_over_at = models.DateTimeField(null=True, blank=True)

    handover_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="handed_over_rentals",
        null=True,
        blank=True,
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
        blank=True,
    )

    check_in_result = models.CharField(
        max_length=30,
        choices=CheckInResult.choices,
        null=True,
        blank=True,
    )

    check_in_note = models.TextField(null=True, blank=True)

    lost_settled_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    lost_settled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="lost_rentals_settled",
        null=True,
        blank=True,
    )

    lost_settlement_note = models.TextField(
        null=True,
        blank=True,
    )

    is_direct_return = models.BooleanField(default=False)
    version = models.IntegerField(default=1)

    class Meta:
        db_table = "rental"

        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=RentalStatus.values),
                name="ck_rental_status",
            ),
            models.CheckConstraint(
                condition=(
                    Q(due_at__isnull=True)
                    | Q(handed_over_at__isnull=True)
                    | Q(due_at__gt=F("handed_over_at"))
                ),
                name="ck_due_date_future",
            ),
            models.CheckConstraint(
                condition=Q(version__gt=0),
                name="ck_rental_version_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(check_in_result__isnull=True) | Q(check_in_result__in=CheckInResult.values)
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
                        RentalStatus.RETURN_REQUESTED,
                    ]
                ),
                name="uq_rental_active_item",
            ),
        ]

        indexes = [
            models.Index(
                fields=["member"],
                condition=Q(
                    status__in=[
                        RentalStatus.REQUESTED,
                        RentalStatus.APPROVED,
                        RentalStatus.ON_LOAN,
                        RentalStatus.RETURN_REQUESTED,
                    ]
                ),
                name="idx_rental_active_member",
            ),
            models.Index(
                fields=["pickup_expires_at"],
                condition=Q(status=RentalStatus.APPROVED),
                name="idx_rental_pickup_expiry",
            ),
            models.Index(
                fields=["return_expires_at"],
                condition=Q(status=RentalStatus.RETURN_REQUESTED),
                name="idx_rental_return_expiry",
            ),
            models.Index(
                fields=["due_at"],
                condition=Q(status=RentalStatus.ON_LOAN),
                name="idx_rental_due_at",
            ),
        ]

    def __str__(self):
        return f"Rental #{self.id} - {self.item.unique_number}"


class RentalChecklistResult(models.Model):
    id = models.BigAutoField(primary_key=True)

    rental = models.ForeignKey(
        Rental,
        on_delete=models.CASCADE,
        related_name="checklist_results",
    )

    stage = models.CharField(max_length=20, choices=ChecklistStage.choices)

    part_name = models.CharField(max_length=100)
    expected_quantity = models.IntegerField()
    is_present = models.BooleanField()
    note = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "rental_checklist_result"
        constraints = [
            models.UniqueConstraint(
                fields=["rental", "stage", "part_name"],
                name="uq_rental_checklist_part",
            ),
            models.CheckConstraint(
                condition=Q(stage__in=ChecklistStage.values),
                name="ck_checklist_stage",
            ),
            models.CheckConstraint(
                condition=Q(expected_quantity__gt=0),
                name="ck_checklist_quantity",
            ),
        ]

    def __str__(self):
        return f"Rental #{self.rental_id}: {self.part_name}"
