import io
from itertools import count

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from core.models import Item, ItemPart, ItemStatus, Member, Photo, PhotoKind, RoleType


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


def make_png_upload(name: str = "photo.png", color: tuple[int, int, int] = (20, 120, 200)):
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=color)
    img.save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


@pytest.fixture
def png_upload():
    return make_png_upload


@pytest.fixture
def make_member(db, settings):
    # Fast hasher so tests don't spend time on PBKDF2
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

    def create_member(
        user_id="member01",
        name="Kim Member",
        password="password123",
        role=RoleType.MEMBER,
        **kwargs,
    ):
        return Member.objects.create_user(
            user_id=user_id,
            name=name,
            password=password,
            role=role,
            **kwargs,
        )

    return create_member

@pytest.fixture
def member(make_member):
    return make_member(user_id="member01", name="Kim Minsu", role=RoleType.MEMBER)


@pytest.fixture
def other_member(make_member):
    return make_member(user_id="member02", name="Lee Jiwon", role=RoleType.MEMBER)


@pytest.fixture
def manager(make_member):
    return make_member(user_id="manager01", name="Park Manager", role=RoleType.MANAGER)


@pytest.fixture
def make_item(db, manager):
    numbers = count(1)

    def create_item(
        *,
        unique_number: str | None = None,
        name: str | None = None,
        item_type: str = "Camera",
        status: str = ItemStatus.AVAILABLE,
        storage_location: str = "Club room, shelf 1",
        condition_note: str = "",
        unavailable_reason: str | None = None,
        parts: list[tuple[str, int]] | None = None,
        with_photo: bool = True,
    ) -> Item:
        idx = next(numbers)
        code = unique_number or f"CAM-{idx:03d}"
        item = Item.objects.create(
            unique_number=code,
            name=name or f"Camera {idx}",
            type=item_type,
            status=status,
            storage_location=storage_location,
            condition_note=condition_note,
            unavailable_reason=unavailable_reason,
        )
        part_rows = parts if parts is not None else [("Body", 1), ("Battery", 2)]
        ItemPart.objects.bulk_create(
            [ItemPart(item=item, name=p_name, quantity=qty) for p_name, qty in part_rows]
        )
        if with_photo:
            upload = make_png_upload(f"{code.lower()}.png")
            Photo.objects.create(
                item=item,
                kind=PhotoKind.REGISTRATION,
                image=upload,
                file_size_bytes=upload.size,
                mime_type="image/png",
                uploaded_by=manager,
            )
        return item

    return create_item


@pytest.fixture
def item(make_item):
    return make_item(unique_number="CAM-001", name="Sony A7 IV", item_type="Camera")
