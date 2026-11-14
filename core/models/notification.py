from django.conf import settings
from django.db import models

from .item import Item
from .rental import Rental


class Notification(models.Model):
    id = models.BigAutoField(primary_key=True)

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )

    type = models.CharField(max_length=50)
    message = models.TextField()

    linked_rental = models.ForeignKey(
        Rental,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
    )

    linked_item = models.ForeignKey(
        Item,
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notification"

    def __str__(self):
        return f"Notification for {self.recipient.user_id}"
