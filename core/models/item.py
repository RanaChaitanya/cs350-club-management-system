from django.db import models
from django.db.models import Q

from .choices import ItemStatus


class Item(models.Model):
    id = models.BigAutoField(primary_key=True)

    unique_number = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=50)

    status = models.CharField(
        max_length=30,
        choices=ItemStatus.choices,
        default=ItemStatus.AVAILABLE,
    )

    storage_location = models.CharField(max_length=255, null=True, blank=True)

    condition_note = models.TextField(null=True, blank=True)
    unavailable_reason = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "item"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=ItemStatus.values),
                name="ck_item_status",
            )
        ]

    def __str__(self):
        return f"{self.unique_number} - {self.name}"


class ItemPart(models.Model):
    id = models.BigAutoField(primary_key=True)

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="parts")

    name = models.CharField(max_length=100)
    quantity = models.IntegerField()

    class Meta:
        db_table = "item_part"
        constraints = [
            models.UniqueConstraint(fields=["item", "name"], name="uq_item_part_name"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="ck_item_part_quantity"),
        ]
        indexes = [models.Index(fields=["item"], name="idx_item_part_item")]

    def __str__(self):
        return f"{self.item.unique_number}: {self.name}"
