from datetime import datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from core.models import (
    Item,
    ItemStatus,
    Member,
    Rental,
    RentalStatus,
    RoleType,
    StatusLog,
    Warning,
    WarningChannel,
)
from rentals.services import RentalActionError, request_rental
from returns import services

pytestmark = pytest.mark.django_db
KST = ZoneInfo("Asia/Seoul")


@pytest.fixture(autouse=True)
def configure_tests(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def now(monkeypatch):
    value = datetime(2026, 12, 10, 12, tzinfo=KST)
    monkeypatch.setattr(timezone, "now", lambda: value)
    return value


@pytest.fixture
def member():
    return Member.objects.create_user(
        user_id="overdue-member", name="Test Member", password="test-password",
        contact_number="010-0000-0000",
    )


@pytest.fixture
def manager():
    return Member.objects.create_user(
        user_id="overdue-manager", name="Test Manager", password="test-password",
        role=RoleType.MANAGER,
    )


@pytest.fixture
def make_rental(member, now):
    def create(days=8):
        due_at = datetime.combine(
            now.date() - timedelta(days=days), time(23, 59, 59), tzinfo=KST,
        )
        item = Item.objects.create(
            unique_number=f"TEST-{uuid4().hex[:8]}", name="Test Camera",
            type="Equipment", status=ItemStatus.ON_LOAN,
        )
        return Rental.objects.create(
            item=item, member=member, status=RentalStatus.ON_LOAN,
            handed_over_at=due_at - timedelta(days=7), due_at=due_at,
        )

    return create


@pytest.fixture
def rental(make_rental):
    return make_rental()


def perform(action, rental, manager, **kwargs):
    functions = {
        "warning": services.record_warning,
        "lost": services.mark_lost,
        "settle": services.settle_lost_rental,
    }
    defaults = {
        "warning": {"channel": WarningChannel.PHONE, "note": "Contacted member."},
        "lost": {"reason": "Equipment missing."},
        "settle": {"note": "Settlement completed."},
    }
    data = {
        "rental_id": rental.pk, "manager": manager,
        "expected_version": rental.version, **defaults[action], **kwargs,
    }
    return functions[action](**data)


@pytest.fixture
def lost_rental(rental, manager):
    perform("lost", rental, manager)
    rental.refresh_from_db()
    return rental


def test_overdue_sorting(make_rental):
    recent = make_rental(days=2)
    oldest = make_rental(days=10)
    middle = make_rental(days=5)
    make_rental(days=-2)
    assert list(services.get_overdue_rentals().values_list("pk", flat=True)) == [
        oldest.pk, middle.pk, recent.pk,
    ]


@pytest.mark.parametrize("days, expected", [(6, False), (7, True), (8, True)])
def test_long_term_threshold(make_rental, days, expected):
    rental = make_rental(days=days)
    assert services.overdue_days(rental) == days
    assert services.is_long_term_overdue(rental) is expected


@pytest.mark.parametrize("channel", [WarningChannel.PHONE, WarningChannel.IN_PERSON])
def test_record_warning(rental, manager, now, channel):
    version = rental.version
    warning = perform("warning", rental, manager, channel=channel, note="  Called member.  ")
    rental.refresh_from_db()
    assert warning.rental == rental
    assert warning.recipient == rental.member
    assert warning.issued_by == manager
    assert warning.channel == channel
    assert warning.note == "Called member."
    assert warning.issued_at == now
    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.version == version + 1
    assert not StatusLog.objects.exists()


def test_warning_rejects_duplicate_submission(rental, manager):
    perform("warning", rental, manager)
    with pytest.raises(services.ReturnActionError):
        perform("warning", rental, manager)
    assert rental.warnings.count() == 1


@pytest.mark.parametrize("days", [0, -2])
def test_warning_requires_overdue_rental(make_rental, manager, days):
    rental = make_rental(days=days)
    with pytest.raises(services.ReturnActionError):
        perform("warning", rental, manager)
    assert not rental.warnings.exists()


def test_invalid_warning_channel(rental, manager):
    with pytest.raises(services.ReturnActionError):
        perform("warning", rental, manager, channel="Invalid")
    assert not Warning.objects.exists()


def test_mark_lost_and_preserve_warning_history(rental, manager):
    warning = perform("warning", rental, manager)
    rental.refresh_from_db()
    original_due = rental.due_at
    version = rental.version
    perform("lost", rental, manager)
    rental.refresh_from_db()
    assert rental.status == RentalStatus.LOST
    assert rental.item.status == ItemStatus.UNAVAILABLE
    assert rental.due_at == original_due
    assert rental.version == version + 1
    assert rental.lost_settled_at is None
    assert "Equipment missing." in rental.item.unavailable_reason
    assert rental.warnings.filter(pk=warning.pk).exists()
    assert not services.get_overdue_rentals().filter(pk=rental.pk).exists()
    assert services.get_unsettled_lost_rentals().filter(pk=rental.pk).exists()
    assert "lost" in services.restriction_reason(rental.member).lower()
    for target_type, target_id, previous, new in [
        ("Rental", rental.pk, RentalStatus.ON_LOAN, RentalStatus.LOST),
        ("Item", rental.item_id, ItemStatus.ON_LOAN, ItemStatus.UNAVAILABLE),
    ]:
        assert StatusLog.objects.filter(
            target_type=target_type, target_id=target_id,
            previous_status=previous, new_status=new, changed_by=manager,
            reason__contains="Equipment missing.",
        ).count() == 1


def test_mark_lost_too_early(make_rental, manager):
    rental = make_rental(days=6)
    with pytest.raises(services.ReturnActionError):
        perform("lost", rental, manager)
    rental.refresh_from_db()
    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN


def test_mark_lost_requires_reason(rental, manager):
    with pytest.raises(services.ReturnActionError):
        perform("lost", rental, manager, reason="   ")
    assert not StatusLog.objects.exists()


def test_cannot_mark_pending_return_lost(rental, manager):
    services.request_return(rental_id=rental.pk, member=rental.member, expected_version=rental.version)
    rental.refresh_from_db()
    with pytest.raises(services.ReturnActionError):
        perform("lost", rental, manager)
    rental.refresh_from_db()
    assert rental.status == RentalStatus.RETURN_REQUESTED
    assert rental.item.status == ItemStatus.AWAITING_CHECKIN


def test_mark_lost_rolls_back_on_logging_failure(rental, manager, monkeypatch):
    original_log = services.log_status_change

    def fail_item_log(target, *args, **kwargs):
        if isinstance(target, Item):
            raise RuntimeError("Simulated audit log failure")
        return original_log(target, *args, **kwargs)

    monkeypatch.setattr(services, "log_status_change", fail_item_log)
    version = rental.version
    with pytest.raises(RuntimeError, match="Simulated audit log failure"):
        perform("lost", rental, manager)
    rental.refresh_from_db()
    assert rental.status == RentalStatus.ON_LOAN
    assert rental.item.status == ItemStatus.ON_LOAN
    assert rental.item.unavailable_reason is None
    assert rental.version == version
    assert not StatusLog.objects.exists()


def test_unsettled_lost_blocks_borrowing(lost_rental, manager):
    item = Item.objects.create(unique_number="NEW-ITEM", name="Tripod", type="Equipment")
    with pytest.raises(RentalActionError, match="Renting is restricted"):
        request_rental(member=lost_rental.member, item_id=item.pk)
    assert not Rental.objects.filter(item=item).exists()
    perform("settle", lost_rental, manager)
    new_rental = request_rental(member=lost_rental.member, item_id=item.pk)
    assert new_rental.status == RentalStatus.REQUESTED


def test_settlement_preserves_final_states(lost_rental, manager, now):
    rental = lost_rental
    version = rental.version
    logs = StatusLog.objects.count()
    perform("settle", rental, manager, note="  Settlement completed.  ")
    rental.refresh_from_db()
    assert rental.status == RentalStatus.LOST
    assert rental.item.status == ItemStatus.UNAVAILABLE
    assert rental.lost_settled_at == now
    assert rental.lost_settled_by == manager
    assert rental.lost_settlement_note == "Settlement completed."
    assert rental.version == version + 1
    assert StatusLog.objects.count() == logs
    assert services.restriction_reason(rental.member) is None
    assert not services.get_unsettled_lost_rentals().filter(pk=rental.pk).exists()


def test_identical_settlement_retry(lost_rental, manager, now):
    rental = lost_rental
    version = rental.version
    perform("settle", rental, manager, now=now)
    rental.refresh_from_db()
    perform("settle", rental, manager, expected_version=version, now=now + timedelta(hours=1))
    rental.refresh_from_db()
    assert rental.lost_settled_at == now
    assert rental.version == version + 1
    assert rental.lost_settled_by == manager
    assert rental.lost_settlement_note == "Settlement completed."


@pytest.mark.parametrize("change", ["note", "manager", "version"])
def test_conflicting_settlement_retry(lost_rental, manager, change):
    rental = lost_rental
    version = rental.version
    perform("settle", rental, manager)
    rental.refresh_from_db()
    original_time = rental.lost_settled_at
    actor = manager
    kwargs = {"expected_version": version}
    if change == "note":
        kwargs["note"] = "Different settlement."
    elif change == "manager":
        actor = Member.objects.create_user(
            user_id="other-manager", name="Other Manager", password="test-password", role=RoleType.MANAGER,
        )
    else:
        kwargs["expected_version"] = rental.version
    with pytest.raises(services.ReturnActionError):
        perform("settle", rental, actor, **kwargs)
    rental.refresh_from_db()
    assert rental.lost_settled_at == original_time
    assert rental.lost_settled_by == manager
    assert rental.lost_settlement_note == "Settlement completed."
    assert rental.version == version + 1


def test_only_lost_rentals_can_be_settled(rental, manager):
    with pytest.raises(services.ReturnActionError):
        perform("settle", rental, manager)
    rental.refresh_from_db()
    assert rental.lost_settled_at is None


@pytest.mark.parametrize("note", ["   ", "a" * 501])
def test_invalid_settlement_note(lost_rental, manager, note):
    with pytest.raises(services.ReturnActionError):
        perform("settle", lost_rental, manager, note=note)
    lost_rental.refresh_from_db()
    assert lost_rental.lost_settled_at is None


def test_settlement_preserves_other_restrictions(lost_rental, make_rental, manager):
    overdue = make_rental(days=3)
    another_lost = make_rental(days=9)
    perform("lost", another_lost, manager)
    another_lost.refresh_from_db()
    perform("settle", lost_rental, manager)
    reason = services.restriction_reason(lost_rental.member)
    assert lost_rental.item.unique_number not in reason
    assert overdue.item.unique_number in reason
    assert another_lost.item.unique_number in reason
    perform("settle", another_lost, manager)
    services.request_return(rental_id=overdue.pk, member=overdue.member, expected_version=overdue.version)
    assert services.restriction_reason(lost_rental.member) is None


@pytest.mark.parametrize("action", ["warning", "lost", "settle"])
def test_stale_version_rejected(rental, manager, action):
    if action == "settle":
        perform("lost", rental, manager)
        rental.refresh_from_db()
    version = rental.version
    with pytest.raises(services.ReturnActionError):
        perform(action, rental, manager, expected_version=version + 1)
    rental.refresh_from_db()
    assert rental.version == version
    assert not rental.warnings.exists()
    assert rental.lost_settled_at is None


@pytest.mark.parametrize("actor_type", ["member", "deactivated", "demoted"])
def test_unauthorized_service_actions(rental, make_rental, member, manager, actor_type):
    lost = make_rental()
    perform("lost", lost, manager)
    lost.refresh_from_db()
    actor = member if actor_type == "member" else manager
    if actor_type == "deactivated":
        Member.objects.filter(pk=manager.pk).update(is_active=False)
    elif actor_type == "demoted":
        Member.objects.filter(pk=manager.pk).update(role=RoleType.MEMBER)
    for action, target in [("warning", rental), ("lost", rental), ("settle", lost)]:
        with pytest.raises(PermissionDenied):
            perform(action, target, actor)
    rental.refresh_from_db()
    lost.refresh_from_db()
    assert rental.status == RentalStatus.ON_LOAN
    assert not rental.warnings.exists()
    assert lost.lost_settled_at is None


def test_manager_dashboard_and_actions(client, rental, manager, make_rental):
    recent = make_rental(days=3)
    lost = make_rental(days=9)
    perform("lost", lost, manager)
    perform("warning", rental, manager)
    client.force_login(manager)
    response = client.get(reverse("returns:overdue"))
    assert response.status_code == 200
    assert list(response.context["overdue_rentals"]) == [rental, recent]
    assert list(response.context["lost_rentals"]) == [lost]
    assert response.context["long_term_count"] == 1
    assert b"010-0000-0000" in response.content
    assert b"Contacted member." in response.content
    for route, target in [("record_warning", rental), ("mark_lost", rental), ("settle_lost", lost)]:
        assert client.get(reverse(f"returns:{route}", args=[target.pk])).status_code == 200
    assert client.get(reverse("returns:mark_lost", args=[recent.pk])).status_code == 302


def test_member_denied_manager_views(client, rental, lost_rental, member):
    client.force_login(member)
    assert client.get(reverse("returns:overdue")).status_code == 403
    for route in ["record_warning", "mark_lost", "settle_lost"]:
        url = reverse(f"returns:{route}", args=[rental.pk])
        assert client.get(url).status_code == 403
        assert client.post(url).status_code == 403


def test_manager_action_posts(client, rental, manager):
    client.force_login(manager)
    for route, data in [
        ("record_warning", {"channel": WarningChannel.PHONE, "note": "Called."}),
        ("mark_lost", {"reason": "Equipment missing."}),
        ("settle_lost", {"note": "Settlement completed."}),
    ]:
        rental.refresh_from_db()
        response = client.post(reverse(f"returns:{route}", args=[rental.pk]), {"version": rental.version, **data})
        assert response.status_code == 302
        assert response.url == reverse("returns:overdue")
    rental.refresh_from_db()
    assert rental.warnings.count() == 1
    assert rental.status == RentalStatus.LOST
    assert rental.item.status == ItemStatus.UNAVAILABLE
    assert rental.lost_settled_at is not None


def test_manager_actions_require_csrf(rental, manager):
    client = Client(enforce_csrf_checks=True)
    client.force_login(manager)
    for route in ["record_warning", "mark_lost", "settle_lost"]:
        assert client.post(reverse(f"returns:{route}", args=[rental.pk])).status_code == 403