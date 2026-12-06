import io
from types import SimpleNamespace

import pytest
from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.utils.datastructures import MultiValueDict
from PIL import Image

from core import photos
from core.photos import (
    PhotosField,
    atomic_with_files,
    photo_upload_to,
    private_file_response,
    validate_photos,
)


def make_image(name="photo.jpg", image_format="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format=image_format)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/jpeg")


@pytest.fixture
def storage(tmp_path):
    return FileSystemStorage(location=tmp_path)


class StoredFile:
    """Stand-in for a model's FieldFile: a name inside a storage."""

    def __init__(self, storage, name):
        self.storage = storage
        self.name = name

    def __bool__(self):
        return bool(self.name)

    def open(self, mode="rb"):
        return self.storage.open(self.name, mode)


# --- photo_upload_to ---------------------------------------------------------


def test_upload_path_is_random_and_keeps_extension():
    first = photo_upload_to(None, "IMG_0001.JPG")
    second = photo_upload_to(None, "IMG_0001.JPG")

    assert first != second
    assert first.startswith("photos/")
    assert first.endswith(".jpg")
    assert "IMG_0001" not in first


# --- validate_photos ---------------------------------------------------------


def test_valid_photos_pass():
    validate_photos([make_image(), make_image("b.png", "PNG"), make_image("c.webp", "WEBP")])


def test_too_few_photos_are_rejected():
    with pytest.raises(ValidationError) as error:
        validate_photos([], min_count=1)
    assert error.value.code == "too_few"


def test_too_many_photos_are_rejected():
    with pytest.raises(ValidationError) as error:
        validate_photos([make_image() for _ in range(6)])
    assert error.value.code == "too_many"


def test_photo_over_size_limit_is_rejected(monkeypatch):
    monkeypatch.setattr(photos, "MAX_PHOTO_SIZE", 10)

    with pytest.raises(ValidationError) as error:
        validate_photos([make_image()])
    assert error.value.code == "too_large"


def test_non_image_is_rejected():
    fake = SimpleUploadedFile("photo.jpg", b"definitely not an image")

    with pytest.raises(ValidationError) as error:
        validate_photos([fake])
    assert error.value.code == "invalid_image"


def test_validation_leaves_files_readable_from_start():
    image = make_image()
    validate_photos([image])

    assert image.tell() == 0


# --- PhotosField -------------------------------------------------------------


class RequiredPhotosForm(forms.Form):
    photos = PhotosField()


class OptionalPhotosForm(forms.Form):
    photos = PhotosField(min_count=0)


def bind(form_class, *files):
    return form_class(data={}, files=MultiValueDict({"photos": list(files)}))


def test_field_returns_list_of_files():
    form = bind(RequiredPhotosForm, make_image("a.jpg"), make_image("b.jpg"))

    assert form.is_valid(), form.errors
    assert [f.name for f in form.cleaned_data["photos"]] == ["a.jpg", "b.jpg"]


def test_required_field_without_photos_is_invalid():
    form = bind(RequiredPhotosForm)

    assert not form.is_valid()
    assert "photos" in form.errors


def test_optional_field_without_photos_is_valid():
    form = bind(OptionalPhotosForm)

    assert form.is_valid(), form.errors
    assert form.cleaned_data["photos"] == []


def test_field_rejects_more_than_five_photos():
    form = bind(RequiredPhotosForm, *[make_image(f"{i}.jpg") for i in range(6)])

    assert not form.is_valid()


def test_widget_allows_multiple_images_without_forcing_camera():
    html = str(RequiredPhotosForm()["photos"])

    assert "multiple" in html
    assert 'accept="image/*"' in html
    assert "capture" not in html


# --- atomic_with_files -------------------------------------------------------


@pytest.mark.django_db
def test_files_are_kept_when_the_action_succeeds(storage):
    with atomic_with_files() as saved:
        name = storage.save("photo.jpg", ContentFile(b"data"))
        saved.track(SimpleNamespace(storage=storage, name=name))

    assert storage.exists(name)


@pytest.mark.django_db
def test_files_are_deleted_when_the_action_fails(storage):
    with pytest.raises(RuntimeError):
        with atomic_with_files() as saved:
            name = storage.save("photo.jpg", ContentFile(b"data"))
            saved.track(SimpleNamespace(storage=storage, name=name))
            raise RuntimeError("status change failed")

    assert not storage.exists(name)


# --- private_file_response ---------------------------------------------------


def test_private_response_streams_file_without_public_caching(storage):
    name = storage.save("photo.jpg", make_image())

    response = private_file_response(StoredFile(storage, name))

    assert response.status_code == 200
    assert response["Content-Type"] == "image/jpeg"
    assert response["Cache-Control"].startswith("private")
    assert b"".join(response.streaming_content) == storage.open(name).read()


def test_private_response_for_missing_file_is_404(storage):
    with pytest.raises(Http404):
        private_file_response(StoredFile(storage, "photos/gone.jpg"))


def test_private_thumbnail_reduces_image_dimensions_and_keeps_original(storage):
    original = io.BytesIO()
    Image.new("RGB", (1280, 960)).save(original, format="JPEG")
    name = storage.save("large-photo.jpg", ContentFile(original.getvalue()))
    stored = StoredFile(storage, name)

    response = private_file_response(stored, thumbnail=True)

    assert response["Content-Type"] == "image/webp"
    assert response["Cache-Control"] == "private, no-store"
    with Image.open(io.BytesIO(response.content)) as thumbnail:
        assert thumbnail.size == (320, 240)
    with storage.open(name) as photo, Image.open(photo) as full_size:
        assert full_size.size == (1280, 960)
