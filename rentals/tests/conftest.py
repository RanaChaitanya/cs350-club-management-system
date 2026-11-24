from itertools import count

import pytest

from core.models import Item, ItemStatus, Member, RoleType


@pytest.fixture
def make_member(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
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
def make_item():
    numbers = count(1)

    def create_item(*, status=ItemStatus.AVAILABLE):
        number = next(numbers)
        return Item.objects.create(
            unique_number=f"CT-{number:03d}", name=f"Camera {number}", type="Camera", status=status
        )

    return create_item


@pytest.fixture
def member(make_member):
    return make_member()


@pytest.fixture
def other_member(make_member):
    return make_member()


@pytest.fixture
def manager(make_member):
    return make_member(role=RoleType.MANAGER)


@pytest.fixture
def item(make_item):
    return make_item()
