from datetime import timedelta
from io import BytesIO

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.models import (
    CheckInResult,
    ChecklistStage,
    Item,
    ItemStatus,
    Member,
    Notification,
    Photo,
    PhotoKind,
    Rental,
    RentalChecklistResult,
    RentalStatus,
    RoleType,
    StatusLog,
)
from rentals.services import days_late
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
        user_id="checkin-member",
        name="Test Member",
        password="test-password",
    )


@pytest.fixture
def manager():
    return Member.objects.create_user(
        user_id="checkin-manager",
        name="Test Manager",
        password="test-password",
        role=RoleType.MANAGER,
    )


@pytest.fixture
def rental(member):
    now = timezone.now()

    item = Item.objects.create(
        unique_number="CHECKIN-001",
        name="Test Camera",
        type="Camera",
        status=ItemStatus.ON_LOAN,
    )

    rental = Rental.objects.create(
        item=item,
        member=member,
        status=RentalStatus.ON_LOAN,
        handed_over_at=now - timedelta(days=2),
        due_at=now + timedelta(days=5),
    )

    RentalChecklistResult.objects.create(
        rental=rental,
        stage=ChecklistStage.HANDOVER,
        part_name="Battery",
        expected_quantity=1,
        is_present=True,
    )

    return rental


@pytest.fixture
def pending_return(rental):
    services.request_return(
        rental_id=rental.pk,
        member=rental.member,
        expected_version=rental.version,
    )

    rental.refresh_from_db()
    return rental


def make_photo():
    buffer = BytesIO()

    Image.new("RGB", (20, 20), "purple").save(
        buffer,
        format="JPEG",
    )

    return SimpleUploadedFile(
        "checkin.jpg",
        buffer.getvalue(),
        content_type="image/jpeg",
    )


def check_in(rental, manager, **kwargs):
    data = {
        "rental_id": rental.pk,
        "manager": manager,
        "expected_version": rental.version,
        "photos": [make_photo()],
        "checklist": {
            part.pk: (True, "")
            for part in services.get_check_in_parts(rental)
        },
        "result": CheckInResult.OK,
        "note": "",
    }

    data.update(kwargs)

    return services.record_check_in(**data)


def test_normal_check_in(pending_return, manager):
    rental = pending_return

    original_request = rental.return_requested_at
    original_due = rental.due_at
    original_version = rental.version

    check_in(rental, manager)

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURNED
    assert rental.item.status == ItemStatus.AVAILABLE
    assert rental.check_in_result == CheckInResult.OK
    assert rental.check_in_manager == manager
    assert rental.checked_in_at is not None
    assert rental.return_requested_at == original_request
    assert rental.return_expires_at is None
    assert rental.due_at == original_due
    assert rental.version == original_version + 1
    assert not rental.is_direct_return

    assert rental.photos.filter(
        kind=PhotoKind.CHECK_IN
    ).count() == 1

    assert rental.checklist_results.filter(
        stage=ChecklistStage.CHECK_IN,
        part_name="Battery",
        is_present=True,
    ).exists()

    assert Notification.objects.filter(
        recipient=rental.member,
        linked_rental=rental,
        type="check_in_completed",
    ).exists()

    assert StatusLog.objects.filter(
        target_type="Rental",
        target_id=rental.pk,
        previous_status=RentalStatus.RETURN_REQUESTED,
        new_status=RentalStatus.RETURNED,
    ).exists()


def test_damaged_check_in(pending_return, manager):
    rental = pending_return
    part = services.get_check_in_parts(rental).get()

    check_in(
        rental,
        manager,
        result=CheckInResult.DAMAGED_OR_MISSING,
        note="Battery missing",
        checklist={part.pk: (False, "Missing")},
    )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURNED
    assert rental.item.status == ItemStatus.UNAVAILABLE
    assert rental.item.unavailable_reason == "Battery missing"

    assert rental.checklist_results.filter(
        stage=ChecklistStage.CHECK_IN,
        is_present=False,
    ).exists()


def test_damage_requires_reason(pending_return, manager):
    with pytest.raises(services.ReturnActionError):
        check_in(
            pending_return,
            manager,
            result=CheckInResult.DAMAGED_OR_MISSING,
        )

    pending_return.refresh_from_db()

    assert pending_return.status == RentalStatus.RETURN_REQUESTED


def test_missing_part_cannot_be_ok(pending_return, manager):
    part = services.get_check_in_parts(pending_return).get()

    with pytest.raises(services.ReturnActionError):
        check_in(
            pending_return,
            manager,
            checklist={part.pk: (False, "")},
        )


def test_direct_return(rental, manager):
    original_due = rental.due_at

    check_in(rental, manager)

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURNED
    assert rental.item.status == ItemStatus.AVAILABLE
    assert rental.is_direct_return
    assert rental.return_requested_at == rental.checked_in_at
    assert rental.due_at == original_due


def test_check_in_requires_photos(pending_return, manager):
    with pytest.raises(services.ReturnActionError):
        check_in(pending_return, manager, photos=[])

    pending_return.refresh_from_db()

    assert pending_return.status == RentalStatus.RETURN_REQUESTED


def test_duplicate_check_in(pending_return, manager):
    check_in(pending_return, manager)

    with pytest.raises(services.ReturnActionError):
        check_in(pending_return, manager)

    pending_return.refresh_from_db()

    assert pending_return.status == RentalStatus.RETURNED

    assert pending_return.photos.filter(
        kind=PhotoKind.CHECK_IN
    ).count() == 1


def test_reject_return(pending_return, manager):
    rental = pending_return
    original_due = rental.due_at

    services.reject_return_request(
        rental_id=rental.pk,
        manager=manager,
        expected_version=rental.version,
        reason="Member did not bring the item.",
    )

    rental.refresh_from_db()

    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.return_requested_at is None
    assert rental.return_expires_at is None
    assert rental.due_at == original_due

    assert Notification.objects.filter(
        recipient=rental.member,
        linked_rental=rental,
        type="return_request_rejected",
    ).exists()


def test_rejection_requires_reason(pending_return, manager):
    with pytest.raises(services.ReturnActionError):
        services.reject_return_request(
            rental_id=pending_return.pk,
            manager=manager,
            expected_version=pending_return.version,
            reason=" ",
        )


def test_lateness_uses_return_request(pending_return, manager):
    rental = pending_return
    now = timezone.now()

    rental.due_at = now - timedelta(days=1)

    rental.return_requested_at = (
        rental.due_at - timedelta(hours=1)
    )

    rental.return_expires_at = (
        rental.return_requested_at + timedelta(hours=72)
    )

    rental.save(update_fields=[
        "due_at",
        "return_requested_at",
        "return_expires_at",
    ])

    check_in(rental, manager)

    rental.refresh_from_db()

    assert rental.checked_in_at > rental.due_at

    assert days_late(
        rental.due_at,
        requested_at=rental.return_requested_at,
    ) == 0


def test_expired_return_cannot_be_checked_in(
    pending_return,
    manager,
):
    rental = pending_return

    rental.return_expires_at = (
        timezone.now() - timedelta(seconds=1)
    )

    rental.save(update_fields=["return_expires_at"])

    with pytest.raises(services.ReturnActionError):
        check_in(rental, manager)

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED


def test_ordinary_member_cannot_check_in(
    pending_return,
    member,
):
    with pytest.raises(PermissionDenied):
        check_in(pending_return, member)


@pytest.mark.parametrize("failure", [OSError, OperationalError])
def test_check_in_failure_rolls_back(
    pending_return,
    manager,
    monkeypatch,
    tmp_path,
    failure,
):
    rental = pending_return

    original_version = rental.version
    original_save = Photo.save

    def fail_save(self, *args, **kwargs):
        original_save(self, *args, **kwargs)
        raise failure("Simulated saving failure")

    monkeypatch.setattr(Photo, "save", fail_save)

    with pytest.raises(services.ReturnActionError):
        check_in(rental, manager)

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED
    assert rental.item.status == ItemStatus.AWAITING_CHECKIN
    assert rental.checked_in_at is None
    assert rental.version == original_version

    assert not rental.checklist_results.filter(
        stage=ChecklistStage.CHECK_IN
    ).exists()

    assert not rental.photos.filter(
        kind=PhotoKind.CHECK_IN
    ).exists()

    assert not Notification.objects.filter(
        type="check_in_completed",
        linked_rental=rental,
    ).exists()

    assert not any(
        path.is_file() for path in tmp_path.rglob("*")
    )


def test_manager_check_in_views(
    client,
    pending_return,
    manager,
):
    client.force_login(manager)

    assert client.get(
        reverse("returns:check_in")
    ).status_code == 200

    assert client.get(
        reverse(
            "returns:check_in_detail",
            args=[pending_return.pk],
        )
    ).status_code == 200

    assert client.get(
        reverse(
            "returns:reject_request",
            args=[pending_return.pk],
        )
    ).status_code == 200


def test_member_denied_manager_views(
    client,
    pending_return,
    member,
):
    client.force_login(member)

    assert client.get(
        reverse("returns:check_in")
    ).status_code == 403

    for route in [
        "returns:check_in_detail",
        "returns:reject_request",
    ]:
        url = reverse(route, args=[pending_return.pk])

        assert client.get(url).status_code == 403
        assert client.post(url).status_code == 403


def test_check_in_view_preserves_invalid_form(
    client,
    pending_return,
    manager,
):
    rental = pending_return
    part = services.get_check_in_parts(rental).get()

    client.force_login(manager)

    response = client.post(
        reverse(
            "returns:check_in_detail",
            args=[rental.pk],
        ),
        {
            "version": rental.version,
            "result": CheckInResult.OK,
            "note": "Inspection note",
            f"part_{part.pk}_present": "on",
            f"part_{part.pk}_note": "Battery inspected",
        },
    )

    assert response.status_code == 200

    form = response.context["form"]

    assert form.errors
    assert form["note"].value() == "Inspection note"

    assert form[
        f"part_{part.pk}_note"
    ].value() == "Battery inspected"

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURN_REQUESTED


def test_successful_check_in_post(
    client,
    pending_return,
    manager,
):
    rental = pending_return
    part = services.get_check_in_parts(rental).get()

    client.force_login(manager)

    response = client.post(
        reverse(
            "returns:check_in_detail",
            args=[rental.pk],
        ),
        {
            "version": rental.version,
            "result": CheckInResult.OK,
            "note": "Good condition",
            "photos": [make_photo()],
            f"part_{part.pk}_present": "on",
        },
    )

    assert response.status_code == 302

    rental.refresh_from_db()

    assert rental.status == RentalStatus.RETURNED
    assert rental.item.status == ItemStatus.AVAILABLE
