from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone

from core.models import Item, Photo, Rental, StatusLog
from core.models.choices import ItemStatus, PhotoKind, RentalStatus
from items import services
from items.selectors import build_item_history, due_date_for, filter_items, item_types
from items.services import (
    ItemActionError,
    default_prefix,
    mark_available,
    mark_unavailable,
    register_item,
    update_item,
)


@pytest.mark.django_db
class TestRegistration:
    def test_sequential_numbers_and_never_reuses_gaps(self, manager, png_upload):
        first = register_item(
            manager=manager,
            name="Sony A7",
            type="Camera",
            storage_location="Shelf A",
            condition_note="Mint",
            parts=[{"name": "Body", "quantity": 1}],
            photos=[png_upload("1.png")],
        )
        second = register_item(
            manager=manager,
            name="Canon R6",
            type="Camera",
            parts=[{"name": "Body", "quantity": 1}],
            photos=[png_upload("2.png")],
        )
        tripod = register_item(
            manager=manager,
            name="Manfrotto",
            type="Tripod",
            parts=[{"name": "Leg", "quantity": 1}],
            photos=[png_upload("3.png")],
        )
        assert first.unique_number == "CAM-001"
        assert second.unique_number == "CAM-002"
        assert tripod.unique_number == "TRI-001"

        # Simulate a gap (CAM-005 exists)
        Item.objects.filter(pk=second.pk).update(unique_number="CAM-005")
        third = register_item(
            manager=manager,
            name="Nikon Z6",
            type="Camera",
            parts=[{"name": "Body", "quantity": 1}],
            photos=[png_upload("4.png")],
        )
        assert third.unique_number == "CAM-006"

    def test_prefix_validation_and_fallback(self, manager, png_upload):
        assert default_prefix("---") == "ITM"
        assert default_prefix("Board Game") == "BOA"

        with pytest.raises(ItemActionError):
            register_item(
                manager=manager,
                name="Bad Prefix",
                type="Camera",
                number_prefix="A",
                parts=[{"name": "Body", "quantity": 1}],
                photos=[png_upload()],
            )

        with pytest.raises(ItemActionError):
            register_item(
                manager=manager,
                name="Bad Chars",
                type="Camera",
                number_prefix="CA-1",
                parts=[{"name": "Body", "quantity": 1}],
                photos=[png_upload()],
            )

        custom = register_item(
            manager=manager,
            name="Custom Prefix",
            type="---",
            number_prefix="lens",
            parts=[{"name": "Cap", "quantity": 1}],
            photos=[png_upload()],
        )
        assert custom.unique_number == "LENS-001"

    def test_photo_and_part_validation(self, manager, png_upload):
        with pytest.raises(ItemActionError):
            register_item(
                manager=manager,
                name="No Photos",
                type="Camera",
                parts=[{"name": "Body", "quantity": 1}],
                photos=[],
            )

        with pytest.raises(ItemActionError):
            register_item(
                manager=manager,
                name="Too Many Photos",
                type="Camera",
                parts=[{"name": "Body", "quantity": 1}],
                photos=[png_upload(f"{i}.png") for i in range(6)],
            )

        with pytest.raises(ItemActionError):
            register_item(
                manager=manager,
                name="No Parts",
                type="Camera",
                parts=[],
                photos=[png_upload()],
            )

        with pytest.raises(ItemActionError):
            register_item(
                manager=manager,
                name="Zero Qty",
                type="Camera",
                parts=[{"name": "Body", "quantity": 0}],
                photos=[png_upload()],
            )

        with pytest.raises(ItemActionError):
            register_item(
                manager=manager,
                name="Dup Parts",
                type="Camera",
                parts=[{"name": "Battery", "quantity": 1}, {"name": " battery ", "quantity": 2}],
                photos=[png_upload()],
            )

    def test_creates_photo_and_status_log_and_rolls_back_files_on_failure(
        self, manager, png_upload, media_root, monkeypatch
    ):
        upload = png_upload("valid.png")
        created = register_item(
            manager=manager,
            name="Verified Item",
            type="Camera",
            parts=[{"name": "Body", "quantity": 1}],
            photos=[upload],
        )
        photo = Photo.objects.get(item=created)
        assert photo.kind == PhotoKind.REGISTRATION
        assert photo.uploaded_by == manager
        assert photo.file_size_bytes == upload.size
        assert photo.mime_type == "image/png"

        log = StatusLog.objects.get(
            target_type=StatusLog.TargetType.ITEM,
            target_id=created.pk,
        )
        assert log.previous_status is None
        assert log.new_status == ItemStatus.AVAILABLE
        assert log.changed_by == manager

        # Now force a failure after photo save and confirm zero DB rows and zero leftover files
        def boom(*args, **kwargs):
            raise RuntimeError("Simulated log failure")

        monkeypatch.setattr(services, "log_status_change", boom)
        with pytest.raises(RuntimeError):
            register_item(
                manager=manager,
                name="Rolled Back",
                type="Tripod",
                parts=[{"name": "Leg", "quantity": 1}],
                photos=[png_upload("rollback.png")],
            )

        assert not Item.objects.filter(name="Rolled Back").exists()
        assert Photo.objects.count() == 1
        files_on_disk = [p for p in Path(media_root).rglob("*") if p.is_file()]
        assert len(files_on_disk) == 1


@pytest.mark.django_db
class TestEditAndStatusChanges:
    @pytest.mark.parametrize(
        "rental_status",
        [RentalStatus.APPROVED, RentalStatus.ON_LOAN, RentalStatus.RETURN_REQUESTED],
    )
    def test_parts_locked_during_active_rental_but_metadata_editable(
        self, manager, member, item, rental_status
    ):
        Rental.objects.create(item=item, member=member, status=rental_status)

        with pytest.raises(ItemActionError, match="active rental"):
            update_item(
                item_id=item.pk,
                manager=manager,
                name="Updated Name",
                type="Camera",
                storage_location="Shelf 9",
                condition_note="Scratch on side",
                parts=[{"name": "Body", "quantity": 1}],
            )

        updated = update_item(
            item_id=item.pk,
            manager=manager,
            name="Updated Name",
            type="Camera",
            storage_location="Shelf 9",
            condition_note="Scratch on side",
            parts=[{"name": "Body", "quantity": 1}, {"name": "Battery", "quantity": 2}],
        )
        assert updated.unique_number == "CAM-001"
        assert updated.name == "Updated Name"
        assert updated.storage_location == "Shelf 9"

    def test_parts_editable_when_only_requested_rental_exists(self, manager, member, item):
        Rental.objects.create(item=item, member=member, status=RentalStatus.REQUESTED)
        updated = update_item(
            item_id=item.pk,
            manager=manager,
            name=item.name,
            type=item.type,
            storage_location=item.storage_location,
            condition_note=item.condition_note,
            parts=[{"name": "Strap", "quantity": 1}],
        )
        assert list(updated.parts.values_list("name", "quantity")) == [("Strap", 1)]

    def test_photo_count_bounds_and_soft_purge(self, manager, item, png_upload):
        existing_photo = item.photos.first()
        with pytest.raises(ItemActionError):
            update_item(
                item_id=item.pk,
                manager=manager,
                name=item.name,
                type=item.type,
                parts=[{"name": "Body", "quantity": 1}, {"name": "Battery", "quantity": 2}],
                remove_photo_ids=[existing_photo.pk],
            )

        updated = update_item(
            item_id=item.pk,
            manager=manager,
            name=item.name,
            type=item.type,
            parts=[{"name": "Body", "quantity": 1}, {"name": "Battery", "quantity": 2}],
            new_photos=[png_upload("replacement.png")],
            remove_photo_ids=[existing_photo.pk],
        )
        existing_photo.refresh_from_db()
        assert existing_photo.purged_at is not None
        assert updated.photos.filter(purged_at__isnull=True).count() == 1

    def test_mark_unavailable_and_mark_available(self, manager, item):
        with pytest.raises(ItemActionError):
            mark_unavailable(
                item_id=item.pk,
                manager=manager,
                reason="   ",
                expected_status=ItemStatus.AVAILABLE,
            )

        with pytest.raises(ItemActionError, match="Available"):
            mark_unavailable(
                item_id=item.pk,
                manager=manager,
                reason="Broken lens",
                expected_status=ItemStatus.UNAVAILABLE,
            )

        unavail = mark_unavailable(
            item_id=item.pk,
            manager=manager,
            reason="Broken lens",
            expected_status=ItemStatus.AVAILABLE,
        )
        assert unavail.status == ItemStatus.UNAVAILABLE
        assert unavail.unavailable_reason == "Broken lens"

        # Second call with stale expected_status fails and names current status
        with pytest.raises(ItemActionError, match="Unavailable"):
            mark_unavailable(
                item_id=item.pk,
                manager=manager,
                reason="Again",
                expected_status=ItemStatus.AVAILABLE,
            )

        restored = mark_available(
            item_id=item.pk,
            manager=manager,
            expected_status=ItemStatus.UNAVAILABLE,
            note="Replaced mount",
        )
        assert restored.status == ItemStatus.AVAILABLE
        assert restored.unavailable_reason is None

    @pytest.mark.parametrize(
        "blocked_status",
        [
            ItemStatus.AWAITING_HANDOVER,
            ItemStatus.ON_LOAN,
            ItemStatus.AWAITING_CHECKIN,
            ItemStatus.UNAVAILABLE,
        ],
    )
    def test_mark_unavailable_rejected_from_non_available_statuses(
        self, manager, make_item, blocked_status
    ):
        target = make_item(status=blocked_status)
        before_logs = StatusLog.objects.filter(
            target_type=StatusLog.TargetType.ITEM, target_id=target.pk
        ).count()

        with pytest.raises(ItemActionError):
            mark_unavailable(
                item_id=target.pk,
                manager=manager,
                reason="Attempt",
                expected_status=blocked_status,
            )

        target.refresh_from_db()
        assert target.status == blocked_status
        after_logs = StatusLog.objects.filter(
            target_type=StatusLog.TargetType.ITEM, target_id=target.pk
        ).count()
        assert before_logs == after_logs


@pytest.mark.django_db
class TestSelectors:
    def test_due_date_and_history_merging(self, manager, member, item):
        assert due_date_for(item) is None
        due = timezone.now() + timedelta(days=3)
        rental = Rental.objects.create(
            item=item,
            member=member,
            status=RentalStatus.ON_LOAN,
            due_at=due,
        )
        item.status = ItemStatus.ON_LOAN
        item.save(update_fields=["status", "updated_at"])
        assert due_date_for(item) == due

        StatusLog.objects.create(
            target_type=StatusLog.TargetType.RENTAL,
            target_id=rental.pk,
            previous_status=RentalStatus.APPROVED,
            new_status=RentalStatus.ON_LOAN,
            changed_by=manager,
            reason="Handed over",
        )
        history = build_item_history(item)
        assert len(history) >= 2
        assert history == sorted(history, key=lambda h: h["when"])
        assert any(f"Rental #{rental.pk} ({member.name})" in h["label"] for h in history)
        assert any(h["link"] and "/items/photos/" in h["link"] for h in history)

    def test_filter_items_and_types(self, make_item):
        make_item(unique_number="CAM-010", name="Alpha Cam", item_type="Camera")
        make_item(
            unique_number="TRI-001",
            name="Beta Tripod",
            item_type="Tripod",
            status=ItemStatus.UNAVAILABLE,
        )
        assert item_types() == ["Camera", "Tripod"]

        page = filter_items({"q": "tri-001", "status": "INVALID_STATUS"})
        assert [i.unique_number for i in page.object_list] == ["TRI-001"]
