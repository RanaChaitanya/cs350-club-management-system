from datetime import timedelta
from itertools import count

import pytest
from django.utils import timezone

from core.models import Invitation, Member, RoleType


@pytest.fixture(autouse=True)
def fast_hashers(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def make_member(db):
    numbers = count(1)

    def create_member(*, role=RoleType.MEMBER, is_active=True):
        number = next(numbers)
        return Member.objects.create_user(
            user_id=f"user-{number}",
            name=f"User {number}",
            password="test-password",
            role=role,
            is_active=is_active,
        )

    return create_member


@pytest.fixture
def member(make_member):
    return make_member()


@pytest.fixture
def manager(make_member):
    return make_member(role=RoleType.MANAGER)


@pytest.fixture
def make_invitation(manager):
    def create_invitation(*, code="ABCD2345", status="Unused", expires_in_days=7, **kwargs):
        return Invitation.objects.create(
            code=code,
            issued_by=manager,
            expires_at=timezone.now() + timedelta(days=expires_in_days),
            status=status,
            **kwargs,
        )

    return create_invitation
