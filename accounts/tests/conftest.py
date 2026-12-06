import itertools

import pytest

from core.models import Item, Member, RoleType


@pytest.fixture(autouse=True)
def fast_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def make_member():
    sequence = itertools.count(1)

    def create(**kwargs):
        number = next(sequence)
        return Member.objects.create_user(
            **{
                "user_id": f"person-{number}",
                "name": f"Person {number}",
                "password": "Original-River-418!",
                "contact_number": "010-1234-5678",
                **kwargs,
            }
        )

    return create


@pytest.fixture
def manager(make_member):
    return make_member(role=RoleType.MANAGER)


@pytest.fixture
def member(make_member):
    return make_member()


@pytest.fixture
def item():
    return Item.objects.create(
        unique_number="CAM-ACC", name="Account test camera", type="Camera",
        storage_location="Office",
    )
