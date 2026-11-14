from django.conf import settings
from django.db import models
from django.db.models import Q

from .choices import InvitationStatus


class Invitation(models.Model):
    code = models.CharField(max_length=8, primary_key=True)

    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="issued_invitations",
    )

    note = models.CharField(max_length=100, null=True, blank=True)

    issued_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    status = models.CharField(
        max_length=20,
        choices=InvitationStatus.choices,
        default=InvitationStatus.UNUSED,
    )

    used_by = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="used_invitation",
        null=True,
        blank=True,
    )

    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "invitation"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=InvitationStatus.values),
                name="ck_invitation_status",
            )
        ]

    def __str__(self):
        return self.code
