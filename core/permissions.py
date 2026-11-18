"""
Manager-only access control shared by all apps.

Utilities for checking whether a user is a manager. According to requirements a user
may not reach manager pages in any way unless they are a manager, therefore every manager view
has to be protected with this helpers or mixins (in the case of classes)


Who counts as a manager is decided by `user.is_staff` (see core.models.Member).
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied


def user_is_manager(user) -> bool:
    return user.is_authenticated and user.is_staff


def manager_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not user_is_manager(request.user):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return login_required(wrapper)


class ManagerRequiredMixin(LoginRequiredMixin):
    """Put it first among the base classes: `class X(ManagerRequiredMixin, View)`."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not user_is_manager(request.user):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class MemberRequiredMixin(LoginRequiredMixin):
    """Allow members, but not managers."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_staff:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)