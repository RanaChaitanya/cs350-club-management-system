"""
Helpers for handling photos: uploading, validating, saving and serving them.

- PhotosField is a form field for 1 to 5 photos taken with the phone camera
  or picked from the gallery. Validates count, size and file type.
- photo_upload_to is the upload_to for a model's ImageField; it stores files
  under random, unguessable names.
- atomic_with_files wraps an action that saves photos and changes state
  (handover, check-in). If anything fails, the database rolls back and the
  photos already written to disk are deleted.
- private_file_response sends a stored photo to the browser. Photos are never
  publicly accessible, so the view calling it must check permissions first.
"""

import logging
import uuid
from contextlib import contextmanager
from io import BytesIO
from pathlib import PurePath

from django import forms
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_PHOTOS = 5
MAX_PHOTO_SIZE = 10 * 1024 * 1024
THUMBNAIL_SIZE = (320, 320)
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
logger = logging.getLogger(__name__)


def photo_upload_to(instance, filename):
    extension = PurePath(filename).suffix.lower()
    return f"photos/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{extension}"


def validate_photos(files, *, min_count=1, max_count=MAX_PHOTOS):
    if len(files) < min_count:
        raise ValidationError(
            _("Add at least %(count)d photo(s)."), params={"count": min_count}, code="too_few"
        )
    if len(files) > max_count:
        raise ValidationError(
            _("You can add at most %(count)d photos."), params={"count": max_count}, code="too_many"
        )
    for file in files:
        if file.size > MAX_PHOTO_SIZE:
            raise ValidationError(
                _("%(name)s is larger than 10 MB."), params={"name": file.name}, code="too_large"
            )
        try:
            with Image.open(file) as image:
                image_format = image.format
                image.verify()
        except (UnidentifiedImageError, OSError):
            image_format = None
        finally:
            file.seek(0)
        if image_format not in ALLOWED_FORMATS:
            raise ValidationError(
                _("%(name)s is not a JPEG, PNG or WebP image."),
                params={"name": file.name},
                code="invalid_image",
            )


class PhotosInput(forms.FileInput):
    allow_multiple_selected = True

    def __init__(self, attrs=None):
        super().__init__({"accept": "image/*", **(attrs or {})})


class PhotosField(forms.FileField):
    """Returns a list of uploaded files. Use `min_count=0` for optional photos."""

    widget = PhotosInput

    def __init__(self, *, min_count=1, max_count=MAX_PHOTOS, **kwargs):
        self.min_count = min_count
        self.max_count = max_count
        kwargs.setdefault("required", min_count > 0)
        super().__init__(**kwargs)

    def clean(self, data, initial=None):
        if not data:
            if self.required:
                raise ValidationError(self.error_messages["required"], code="required")
            return []
        clean_single_file = super().clean
        uploads = data if isinstance(data, (list, tuple)) else [data]
        files = [clean_single_file(upload, initial) for upload in uploads]
        validate_photos(files, min_count=self.min_count, max_count=self.max_count)
        return files


class _SavedFiles:
    def __init__(self):
        self._files = []

    def track(self, field_file):
        """Register a file that was just saved, e.g. `photo.image` after `photo.save()`."""
        self._files.append((field_file.storage, field_file.name))

    def delete_all(self):
        for storage, name in self._files:
            try:
                storage.delete(name)
            except OSError:
                logger.exception("Could not remove photo %s after rolling back the action.", name)


@contextmanager
def atomic_with_files():
    """
    Usage:

        with atomic_with_files() as saved:
            photo = Photo.objects.create(rental=rental, image=upload)
            saved.track(photo.image)
            ...  # change statuses; an exception undoes everything

    Use it as the outermost transaction of the action. If it is nested inside
    another atomic block that rolls back later, the files are not removed.
    """
    saved = _SavedFiles()
    try:
        with transaction.atomic():
            yield saved
    except BaseException:
        saved.delete_all()
        raise


def _render_thumbnail(field_file):
    try:
        with field_file.storage.open(field_file.name, "rb") as source, Image.open(source) as image:
            image.thumbnail(THUMBNAIL_SIZE)
            thumbnail = ImageOps.exif_transpose(image)
            with BytesIO() as output:
                thumbnail.save(output, format="WEBP", quality=75)
                return output.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise Http404 from error


def private_file_response(field_file, *, thumbnail=False):
    if not field_file or not field_file.storage.exists(field_file.name):
        raise Http404
    if thumbnail:
        content = cache.get_or_set(
            f"photo-thumbnail:{field_file.name}", lambda: _render_thumbnail(field_file), timeout=3600
        )
        response = HttpResponse(content, content_type="image/webp")
    else:
        try:
            response = FileResponse(field_file.open("rb"))
        except FileNotFoundError as error:
            raise Http404 from error
    response["Cache-Control"] = "private, no-store"
    return response
