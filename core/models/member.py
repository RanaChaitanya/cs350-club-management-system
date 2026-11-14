from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q

from .choices import RoleType


class MemberManager(BaseUserManager):
    def create_user(self, user_id, name, password=None, **extra_fields):
        if not user_id:
            raise ValueError("A user ID is required.")

        if not password:
            raise ValueError("A password is required.")

        user = self.model(user_id=user_id, name=name, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, user_id, name, password=None, **extra_fields):
        # Used by `manage.py createsuperuser` to create the first manager
        # account when the system is installed (SRS 2.3).
        extra_fields["role"] = RoleType.MANAGER
        return self.create_user(user_id, name, password, **extra_fields)


class Member(AbstractBaseUser):
    """
    Project user model (AUTH_USER_MODEL). In ForeignKeys reference it as
    settings.AUTH_USER_MODEL, and in code obtain it with get_user_model().
    """

    id = models.BigAutoField(primary_key=True)

    user_id = models.CharField(max_length=50, unique=True)
    password = models.CharField(max_length=255, db_column="password_hash")

    # AbstractBaseUser normally creates last_login.
    # The architecture report does not include this column.
    last_login = None

    name = models.CharField(max_length=100)
    contact_number = models.CharField(max_length=20, null=True, blank=True)

    role = models.CharField(max_length=20, choices=RoleType.choices, default=RoleType.MEMBER)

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
        """Managers. Read by core.permissions.manager_required and the Django admin."""
        return self.role == RoleType.MANAGER

    # Without PermissionsMixin there are no per-model permissions; the Django
    # admin asks these two methods, so active managers get full admin access.
    def has_perm(self, perm, obj=None):
        return self.is_active and self.is_staff

    def has_module_perms(self, app_label):
        return self.is_active and self.is_staff
