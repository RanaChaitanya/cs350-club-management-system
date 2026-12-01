from datetime import timedelta
from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.models import (
    Item,
    ItemStatus,
    Member,
    Notification,
    Photo,
    PhotoKind,
    Rental,
    RentalStatus,
    RoleType,
    StatusLog,
)
from returns import services

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configure_tests(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher"
    ]


@pytest.fixture
def member():
    return Member.objects.create_user(
        user_id="return-member",
        name="Test Member",
        password="test-password",
    )


@pytest.fixture
def manager():
    return Member.objects.create_user(
        user_id="return-manager",
        name="Test Manager",
        password="test-password",
        role=RoleType.MANAGER,
    )


@pytest.fixture
def other_member():
    return Member.objects.create_user(
        user_id="other-member",
        name="Other Member",
        password="test-password",
    )


@pytest.fixture
def rental(member):
    now = timezone.now()

    item = Item.objects.create(
        unique_number="RETURN-001",
        name="Test Camera",
        type="Equipment",
        status=ItemStatus.ON_LOAN,
    )

    return Rental.objects.create(
        member=member,
        item=item,
        status=RentalStatus.ON_LOAN,
        handed_over_at=now - timedelta(days=2),
        due_at=now + timedelta(days=5),
    )


def make_photo():
    buffer = BytesIO()

    Image.new("RGB", (20, 20), "purple").save(
        buffer,
        format="JPEG",
    )

    return SimpleUploadedFile(
        "return.jpg",
        buffer.getvalue(),
        content_type="image/jpeg",
    )


def submit_return(rental, **kwargs):
    data = {
        "rental_id": rental.pk,
        "member": rental.member,
        "expected_version": rental.version,
    }

    data.update(kwargs)

    return services.request_return(**data)


@pytest.fixture
def pending_return(rental):
    submit_return(rental)
    rental.refresh_from_db()
    return rental


@pytest.mark.parametrize("photo_count", [0, 5])
def test_return_request(rental, manager, photo_count):
    original_due = rental.due_at
    original_version = rental.version

    submit_return(
        rental,
        condition_note="  Good condition  ",
        photos=[make_photo() for _ in range(photo_count)],
    )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED
    assert rental.item.status == ItemStatus.AWAITING_CHECKIN
    assert rental.return_condition_note == "Good condition"
    assert rental.due_at == original_due
    assert rental.version == original_version + 1

    assert rental.return_requested_at is not None

    assert rental.return_expires_at == (
        rental.return_requested_at + timedelta(hours=72)
    )

    assert rental.photos.filter(
        kind=PhotoKind.RETURN_REQUEST,
        uploaded_by=rental.member,
        mime_type="image/jpeg",
    ).count() == photo_count

    assert Notification.objects.filter(
        recipient=manager,
        linked_rental=rental,
        type="return_requested",
    ).count() == 1

    assert StatusLog.objects.filter(
        target_type="Rental",
        target_id=rental.pk,
        previous_status=RentalStatus.ON_LOAN,
        new_status=RentalStatus.RETURN_REQUESTED,
    ).count() == 1

    assert StatusLog.objects.filter(
        target_type="Item",
        target_id=rental.item_id,
        previous_status=ItemStatus.ON_LOAN,
        new_status=ItemStatus.AWAITING_CHECKIN,
    ).count() == 1


@pytest.mark.parametrize(
    "invalid_case",
    ["too_many", "invalid_format", "oversized"],
)
def test_invalid_photos(rental, invalid_case):
    if invalid_case == "too_many":
        photos = [make_photo() for _ in range(6)]

    elif invalid_case == "invalid_format":
        photos = [
            SimpleUploadedFile(
                "invalid.jpg",
                b"Not an image",
                content_type="image/jpeg",
            )
        ]

    else:
        photo = make_photo()

        photos = [
            SimpleUploadedFile(
                "oversized.jpg",
                photo.read() + b"\x00" * (10 * 1024 * 1024),
                content_type="image/jpeg",
            )
        ]

    with pytest.raises(services.ReturnActionError):
        submit_return(rental, photos=photos)

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.return_requested_at is None
    assert rental.return_expires_at is None
    assert rental.version == 1
    assert not rental.photos.exists()
    assert not Notification.objects.exists()
    assert not StatusLog.objects.exists()


def test_duplicate_return_request(pending_return, manager):
    rental = pending_return

    original_version = rental.version
    original_timestamp = rental.return_requested_at

    with pytest.raises(services.ReturnActionError):
        submit_return(rental)

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED
    assert rental.version == original_version
    assert rental.return_requested_at == original_timestamp


def test_cancel_return_request(rental):
    original_due = rental.due_at

    submit_return(
        rental,
        condition_note="Ready to return",
    )

    rental.refresh_from_db()
    original_version = rental.version

    services.cancel_return_request(
        rental_id=rental.pk,
        member=rental.member,
        expected_version=rental.version,
    )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.return_requested_at is None
    assert rental.return_expires_at is None
    assert rental.return_condition_note is None
    assert rental.due_at == original_due
    assert rental.version == original_version + 1

    assert StatusLog.objects.filter(
        target_type="Rental",
        target_id=rental.pk,
        previous_status=RentalStatus.RETURN_REQUESTED,
        new_status=RentalStatus.ON_LOAN,
    ).exists()

    assert StatusLog.objects.filter(
        target_type="Item",
        target_id=rental.item_id,
        previous_status=ItemStatus.AWAITING_CHECKIN,
        new_status=ItemStatus.ON_LOAN,
    ).exists()


def test_stale_cancellation(pending_return):
    rental = pending_return
    previous_version = rental.version

    services.cancel_return_request(
        rental_id=rental.pk,
        member=rental.member,
        expected_version=previous_version,
    )

    rental.refresh_from_db()
    submit_return(rental)
    rental.refresh_from_db()

    new_version = rental.version

    with pytest.raises(services.ReturnActionError):
        services.cancel_return_request(
            rental_id=rental.pk,
            member=rental.member,
            expected_version=previous_version,
        )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED
    assert rental.version == new_version


def test_return_expiry(rental, manager):
    original_due = rental.due_at

    submit_return(rental)
    rental.refresh_from_db()

    deadline = rental.return_expires_at
    original_version = rental.version

    assert services.expire_return_requests(
        now=deadline - timedelta(seconds=1)
    ) == 0

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED

    assert services.expire_return_requests(
        now=deadline
    ) == 1

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.return_requested_at is None
    assert rental.return_expires_at is None
    assert rental.due_at == original_due
    assert rental.version == original_version + 1

    records = Notification.objects.filter(
        linked_rental=rental,
        type="return_request_expired",
    )

    assert records.filter(recipient=rental.member).count() == 1
    assert records.filter(recipient=manager).count() == 1
    assert records.count() == 2

    assert services.expire_return_requests(
        now=deadline
    ) == 0

    assert records.count() == 2

    assert StatusLog.objects.filter(
        target_type="Rental",
        target_id=rental.pk,
        previous_status=RentalStatus.RETURN_REQUESTED,
        new_status=RentalStatus.ON_LOAN,
    ).count() == 1


def test_other_member_cannot_request_return(
    rental,
    other_member,
):
    with pytest.raises(PermissionDenied):
        submit_return(
            rental,
            member=other_member,
        )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN


def test_other_member_cannot_cancel_return(
    pending_return,
    other_member,
):
    rental = pending_return

    with pytest.raises(PermissionDenied):
        services.cancel_return_request(
            rental_id=rental.pk,
            member=other_member,
            expected_version=rental.version,
        )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED


def test_photo_failure_rolls_back(
    rental,
    manager,
    monkeypatch,
    tmp_path,
):
    original_save = Photo.save

    def fail_save(self, *args, **kwargs):
        original_save(self, *args, **kwargs)
        raise OSError("Simulated photo saving failure")

    monkeypatch.setattr(Photo, "save", fail_save)

    with pytest.raises(services.ReturnActionError):
        submit_return(
            rental,
            photos=[make_photo()],
        )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.return_requested_at is None
    assert rental.return_expires_at is None
    assert rental.version == 1

    assert not rental.photos.exists()
    assert not Notification.objects.exists()
    assert not StatusLog.objects.exists()

    assert not any(
        path.is_file()
        for path in tmp_path.rglob("*")
    )


def test_return_request_view(client, rental):
    client.force_login(rental.member)

    url = reverse(
        "returns:request",
        args=[rental.pk],
    )

    assert client.get(url).status_code == 200

    response = client.post(
        url,
        {
            "version": rental.version,
            "condition_note": "Good condition",
            "photos": [make_photo()],
        },
    )

    assert response.status_code == 302

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED
    assert rental.return_condition_note == "Good condition"

    assert rental.photos.filter(
        kind=PhotoKind.RETURN_REQUEST,
    ).count() == 1


def test_invalid_form_preserves_note(client, rental):
    client.force_login(rental.member)

    url = reverse(
        "returns:request",
        args=[rental.pk],
    )

    response = client.post(
        url,
        {
            "version": rental.version,
            "condition_note": "Inspection note",
            "photos": [
                SimpleUploadedFile(
                    "invalid.jpg",
                    b"Not an image",
                    content_type="image/jpeg",
                )
            ],
        },
    )

    assert response.status_code == 200

    form = response.context["form"]

    assert "photos" in form.errors
    assert form["condition_note"].value() == "Inspection note"

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN


def test_cancel_return_view(client, pending_return):
    rental = pending_return

    client.force_login(rental.member)

    url = reverse(
        "returns:cancel_request",
        args=[rental.pk],
    )

    assert client.get(url).status_code == 405

    response = client.post(
        url,
        {"version": rental.version},
    )

    assert response.status_code == 302

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN


def test_other_member_denied_return_views(
    client,
    rental,
    other_member,
):
    client.force_login(other_member)

    request_url = reverse(
        "returns:request",
        args=[rental.pk],
    )

    cancel_url = reverse(
        "returns:cancel_request",
        args=[rental.pk],
    )

    assert client.get(request_url).status_code == 404

    assert client.post(
        request_url,
        {"version": rental.version},
    ).status_code == 404

    submit_return(rental)
    rental.refresh_from_db()

    assert client.post(
        cancel_url,
        {"version": rental.version},
    ).status_code == 404

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED


def test_return_actions_require_csrf(rental):
    client = Client(enforce_csrf_checks=True)
    client.force_login(rental.member)

    request_url = reverse(
        "returns:request",
        args=[rental.pk],
    )

    assert client.post(
        request_url,
        {"version": rental.version},
    ).status_code == 403

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN

    submit_return(rental)
    rental.refresh_from_db()

    cancel_url = reverse(
        "returns:cancel_request",
        args=[rental.pk],
    )

    assert client.post(
        cancel_url,
        {"version": rental.version},
    ).status_code == 403

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED