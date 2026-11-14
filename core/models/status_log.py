from django.conf import settings
from django.db import models
from django.db.models import Q


class StatusLog(models.Model):
    class TargetType(models.TextChoices):
        ITEM = "Item", "Item"
        RENTAL = "Rental", "Rental"

    id = models.BigAutoField(primary_key=True)

    target_type = models.CharField(max_length=20, choices=TargetType.choices)

    # Polymorphic reference: points to either an Item or Rental.
    # This intentionally has no ForeignKey.
    target_id = models.BigIntegerField()

    previous_status = models.CharField(max_length=50, null=True, blank=True)

    new_status = models.CharField(max_length=50)

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="status_changes",
        null=True,
        blank=True,
    )

    changed_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "status_log"
        constraints = [
            models.CheckConstraint(
                condition=Q(target_type__in=["Item", "Rental"]),
                name="ck_status_log_target",
            )
        ]
        indexes = [
            models.Index(fields=["target_type", "target_id"], name="idx_status_log_target"),
        ]

    def __str__(self):
        return f"{self.target_type} #{self.target_id}: {self.new_status}"
