from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """
    Project user model (AUTH_USER_MODEL). Club-specific fields such as role or
    phone number belong here; adding them later is an ordinary migration.

    In ForeignKeys reference it as settings.AUTH_USER_MODEL, and in code obtain
    it with get_user_model(), so nothing depends on this exact class.

    Assumption: core.permissions.manager_required checks `user.is_manager`.
    Provide it here (a field, a property or a group check) when roles are
    added. Until then every user is treated as a regular member.
    """
