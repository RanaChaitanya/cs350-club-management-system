
"""Provide one restriction explanation per rendered authenticated request."""

from django.utils.functional import SimpleLazyObject

from .services import restriction_reason


def rental_restriction(request):
    if not request.user.is_authenticated:
        return {"rental_restriction_reason": None}

    return {
        "rental_restriction_reason": SimpleLazyObject(
            lambda: restriction_reason(request.user)
        ),
    }