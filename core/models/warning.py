from django.conf import settings
from django.db import models
from django.db.models import Q

from .choices import WarningChannel
from .rental import Rental


# PROPOSED MODEL: the report lists this entity but gives no DDL.
# Confirm these fields with your team before finalizing.
class Warning(models.Model):
    class Channel(models.TextChoices):
        IN_PERSON = "In-person", "In-person"
        PHONE = "Phone", "Phone"

    id = models.BigAutoField(primary_key=True)

    rental = models.ForeignKey(Rental, on_delete=models.CASCADE, related_name="warnings")

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="received_warnings",
    )

    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="issued_warnings",
    )

    channel = models.CharField(max_length=20, choices=WarningChannel.choices)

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
