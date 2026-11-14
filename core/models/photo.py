from django.conf import settings
from django.db import models
from django.db.models import Q

from .choices import PhotoKind
from .item import Item
from .rental import Rental


class Photo(models.Model):
    id = models.BigAutoField(primary_key=True)

    item = models.ForeignKey(
        Item,
        on_delete=models.CASCADE,
        related_name="photos",
        null=True,
        blank=True,
    )

    rental = models.ForeignKey(
        Rental,
        on_delete=models.CASCADE,
        related_name="photos",
        null=True,
        blank=True,
    )

    kind = models.CharField(max_length=30, choices=PhotoKind.choices)

    storage_path = models.CharField(max_length=500, unique=True)
    file_size_bytes = models.IntegerField()
    mime_type = models.CharField(max_length=50)

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_photos",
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
                name="ck_photo_exclusive_arc",
            ),
            models.CheckConstraint(
                condition=Q(file_size_bytes__gt=0, file_size_bytes__lte=10485760),
                name="ck_photo_file_size",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=PhotoKind.values),
                name="ck_photo_kind",
            ),
            models.CheckConstraint(
                condition=Q(file_size_bytes__lte=10485760),
                name="ck_photo_max_size",
            ),
        ]
        indexes = [
            models.Index(fields=["item"], name="idx_photo_item"),
            models.Index(fields=["rental"], name="idx_photo_rental"),
        ]

    def __str__(self):
        return self.storage_path
