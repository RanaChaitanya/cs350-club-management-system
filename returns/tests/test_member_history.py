from datetime import timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.models import (
    CheckInResult,
    Item,
    ItemStatus,
    Member,
    Photo,
    PhotoKind,
    Rental,
    RentalStatus,
    RoleType,
    StatusLog,
    Warning,
    WarningChannel,
)
from returns import services
from returns.history import attach_rental_history

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configure(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path

    settings.PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.MD5PasswordHasher"
    ]


@pytest.fixture
def member():
    return Member.objects.create_user(
        user_id="history-member",
        name="Member",
        password="test",
    )


@pytest.fixture
def other():
    return Member.objects.create_user(
        user_id="history-other",
        name="Other",
        password="test",
    )


@pytest.fixture
def manager():
    return Member.objects.create_user(
        user_id="history-manager",
        name="Manager",
        password="test",
        role=RoleType.MANAGER,
    )


def make_rental(
    member,
    status=RentalStatus.RETURNED,
    *,
    name="History Camera",
):
    now = timezone.now()

    item = Item.objects.create(
        unique_number=f"H-{uuid4().hex[:10]}",
        name=name,
        type="Equipment",
        status=(
            ItemStatus.ON_LOAN
            if status == RentalStatus.ON_LOAN
            else ItemStatus.AVAILABLE
        ),
    )

    fields = {
        "handed_over_at": now - timedelta(days=8),
        "due_at": now - timedelta(days=1),
    }

    if status == RentalStatus.RETURNED:
        fields.update(
            return_requested_at=now - timedelta(days=2),
            checked_in_at=now,
            check_in_result=CheckInResult.OK,
            check_in_note="Inspection completed",
        )

    return Rental.objects.create(
        member=member,
        item=item,
        status=status,
        **fields,
    )


def make_photo(
    rental,
    manager,
    kind,
    *,
    purged=False,
):
    buffer = BytesIO()

    Image.new(
        "RGB", (20, 20), "purple"
    ).save(buffer, format="JPEG")

    data = buffer.getvalue()

    return Photo.objects.create(
        rental=rental,
        kind=kind,
        uploaded_by=manager,
        image=SimpleUploadedFile(
            "history.jpg",
            data,
            content_type="image/jpeg",
        ),
        file_size_bytes=len(data),
        mime_type="image/jpeg",
        purged_at=timezone.now() if purged else None,
    )


def make_log(rental, old, new, reason):
    return StatusLog.objects.create(
        target_type=StatusLog.TargetType.RENTAL,
        target_id=rental.pk,
        previous_status=old,
        new_status=new,
        reason=reason,
    )


def test_member_history_shows_inspection_and_chronological_logs(
    client, member, manager,
):
    rental = make_rental(member)

    first = make_log(
        rental,
        RentalStatus.ON_LOAN,
        RentalStatus.RETURN_REQUESTED,
        "Return submitted",
    )

    second = make_log(
        rental,
        RentalStatus.RETURN_REQUESTED,
        RentalStatus.RETURNED,
        "Inspection done",
    )

    handover = make_photo(
        rental,
        manager,
        PhotoKind.HANDOVER,
    )

    checkin = make_photo(
        rental,
        manager,
        PhotoKind.CHECK_IN,
    )

    Warning.objects.create(
        rental=rental,
        recipient=member,
        issued_by=manager,
        channel=WarningChannel.PHONE,
        note="Historical warning",
    )

    client.force_login(member)

    response = client.get(
        reverse("rentals:my_rentals")
    )

    assert response.status_code == 200

    html = response.content.decode()

    assert "Inspection completed" in html
    assert "On time" in html
    assert "Check-in result" in html
    assert "Historical warning" in html

    assert reverse(
        "rentals:photo",
        args=[handover.pk],
    ) in html

    assert reverse(
        "rentals:photo",
        args=[checkin.pk],
    ) in html

    assert html.index(first.reason) < html.index(second.reason)

    assert [
        log.pk
        for log in response.context["past_rentals"][0].history_logs
    ] == [first.pk, second.pk]


def test_other_members_history_is_not_exposed(
    client, member, other, manager,
):
    make_rental(member)

    private = make_rental(
        other,
        name="Other private rental",
    )

    make_log(
        private,
        RentalStatus.ON_LOAN,
        RentalStatus.RETURNED,
        "Private inspection record",
    )

    photo = make_photo(
        private,
        manager,
        PhotoKind.CHECK_IN,
    )

    client.force_login(member)

    response = client.get(
        reverse("rentals:my_rentals")
    )

    assert b"Other private rental" not in response.content

    assert b"Private inspection record" not in response.content

    assert client.get(
        reverse(
            "rentals:photo",
            args=[photo.pk],
        )
    ).status_code == 404


@pytest.mark.parametrize(
    "kind",
    [
        PhotoKind.HANDOVER,
        PhotoKind.CHECK_IN,
    ],
)
def test_purged_photo_is_hidden_and_inaccessible(
    client, member, manager, kind,
):
    rental = make_rental(member)

    photo = make_photo(
        rental,
        manager,
        kind,
        purged=True,
    )

    url = reverse(
        "rentals:photo",
        args=[photo.pk],
    )

    for viewer in (member, manager):
        client.force_login(viewer)

        assert client.get(url).status_code == 404

    client.force_login(member)

    assert url.encode() not in client.get(
        reverse("rentals:my_rentals")
    ).content


def test_history_pagination_preserves_active_rentals(
    client, member,
):
    active = make_rental(
        member,
        RentalStatus.ON_LOAN,
    )

    past = [
        make_rental(member)
        for _ in range(12)
    ]

    client.force_login(member)

    url = reverse("rentals:my_rentals")

    first = client.get(url)
    second = client.get(url, {"page": 2})

    assert len(
        first.context["past_rentals"]
    ) == 10

    assert len(
        second.context["past_rentals"]
    ) == 2

    assert list(
        first.context["active_rentals"]
    ) == [active]

    assert list(
        second.context["active_rentals"]
    ) == [active]

    assert {
        rental.pk
        for rental in [
            *first.context["past_rentals"],
            *second.context["past_rentals"],
        ]
    } == {
        rental.pk for rental in past
    }


def test_history_loader_uses_three_queries(
    member, django_assert_num_queries,
):
    rentals = [
        make_rental(member)
        for _ in range(10)
    ]

    with django_assert_num_queries(3):
        attach_rental_history(rentals)

    with django_assert_num_queries(0):

        for rental in rentals:

            assert rental.history_logs == []
            assert rental.handover_photos == []
            assert rental.check_in_photos == []
            assert rental.history_warnings == []


def test_restriction_visible_on_login_destination_and_profile(
    client, member,
):
    rental = make_rental(
        member,
        RentalStatus.ON_LOAN,
    )

    response = client.post(
        reverse("accounts:login"),
        {
            "username": member.user_id,
            "password": "test",
        },
        follow=True,
    )

    assert response.status_code == 200

    assert b'id="rental-restriction"' in response.content

    assert b"Rental restricted" in response.content

    profile = client.get(
        reverse("accounts:my_page")
    )

    assert profile.content.count(
        b'id="rental-restriction"'
    ) == 1

    assert b"Request its return" in profile.content

    services.request_return(
        rental_id=rental.pk,
        member=member,
        expected_version=rental.version,
    )

    assert b"No rental restrictions" in client.get(
        reverse("accounts:my_page")
    ).content

    assert b'id="rental-restriction"' not in client.get(
        reverse("items:list")
    ).content


def test_lost_restriction_visible_until_settlement(
    client, member, manager,
):
    rental = make_rental(
        member,
        RentalStatus.LOST,
    )

    client.force_login(member)

    url = reverse("accounts:my_page")

    assert b"lost and unsettled" in client.get(
        url
    ).content

    services.settle_lost_rental(
        rental_id=rental.pk,
        manager=manager,
        expected_version=rental.version,
        note="Resolved",
    )

    assert b"No rental restrictions" in client.get(
        url
    ).content


def test_anonymous_login_has_no_restriction_banner(client):
    assert b'id="rental-restriction"' not in client.get(
        reverse("accounts:login")
    ).content


def test_history_uses_valid_return_time_and_excludes_item_logs(
    client, member,
):
    rental = make_rental(member)

    rental.return_requested_at = (
        rental.due_at + timedelta(days=1)
    )

    rental.save(
        update_fields=["return_requested_at"]
    )

    StatusLog.objects.create(
        target_type=StatusLog.TargetType.ITEM,
        target_id=rental.pk,
        previous_status=ItemStatus.ON_LOAN,
        new_status=ItemStatus.AVAILABLE,
        reason="Unrelated item log",
    )

    client.force_login(member)

    response = client.get(
        reverse("rentals:my_rentals")
    )

    assert response.status_code == 200

    assert response.context["past_rentals"][0].final_days_late == 1

    html = " ".join(response.content.decode().split())

    assert "1 day late" in html
    assert "Unrelated item log" not in html