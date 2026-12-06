from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.models import Rental, StatusLog
from core.models.choices import ItemStatus, RentalStatus


@pytest.mark.django_db
class TestItemDetailPrivacyAndRequestArea:
    def test_manager_can_page_back_to_events_beyond_the_former_cap(self, client, manager, item):
        StatusLog.objects.bulk_create([
            StatusLog(
                target_type=StatusLog.TargetType.ITEM, target_id=item.pk,
                new_status=ItemStatus.AVAILABLE, reason=f"Audit event {index:03d}",
            )
            for index in range(201)
        ])
        client.force_login(manager)
        url = reverse("items:detail", args=[item.pk])

        newest = client.get(url)
        assert b"Audit event 200" in newest.content
        assert b"Audit event 000" not in newest.content
        assert b"Older entries" in newest.content

        oldest = client.get(url, {"history_page": 9})
        assert b"Audit event 000" in oldest.content
        assert b"Newer entries" in oldest.content
        assert b"Older entries" not in oldest.content

    def test_due_date_shown_only_on_loan_or_awaiting_checkin_and_no_borrower_leaked(
        self, client, member, other_member, make_item
    ):
        due = timezone.now() + timedelta(days=4)
        loaned = make_item(unique_number="CAM-010", status=ItemStatus.ON_LOAN)
        Rental.objects.create(
            item=loaned,
            member=other_member,
            status=RentalStatus.ON_LOAN,
            due_at=due,
            purpose_note="Secret film shoot for graduation",
        )

        client.force_login(member)
        html_loaned = client.get(reverse("items:detail", args=[loaned.pk])).content.decode()
        assert "Due date" in html_loaned
        assert other_member.name not in html_loaned
        assert "Secret film shoot" not in html_loaned

        checkin_item = make_item(unique_number="CAM-011", status=ItemStatus.AWAITING_CHECKIN)
        Rental.objects.create(
            item=checkin_item,
            member=other_member,
            status=RentalStatus.RETURN_REQUESTED,
            due_at=due,
        )
        html_checkin = client.get(reverse("items:detail", args=[checkin_item.pk])).content.decode()
        assert "Due date" in html_checkin

        avail = make_item(unique_number="CAM-012", status=ItemStatus.AVAILABLE)
        html_avail = client.get(reverse("items:detail", args=[avail.pk])).content.decode()
        assert "Due date" not in html_avail

        awaiting = make_item(unique_number="CAM-013", status=ItemStatus.AWAITING_HANDOVER)
        html_awaiting = client.get(reverse("items:detail", args=[awaiting.pk])).content.decode()
        assert "Due date" not in html_awaiting

    def test_private_fields_hidden_from_member_and_visible_to_manager(
        self, client, member, manager, make_item
    ):
        unavail = make_item(
            unique_number="CAM-020",
            status=ItemStatus.UNAVAILABLE,
            condition_note="Internal sensor dust",
            unavailable_reason="Dropped by Hong Gildong",
        )
        url = reverse("items:detail", args=[unavail.pk])

        client.force_login(member)
        member_html = client.get(url).content.decode()
        assert "Internal sensor dust" not in member_html
        assert "Dropped by Hong Gildong" not in member_html
        assert "Item History" not in member_html
        assert "This item can’t be requested right now." in member_html

        client.force_login(manager)
        manager_html = client.get(url).content.decode()
        assert "Internal sensor dust" in manager_html
        assert "Dropped by Hong Gildong" in manager_html
        assert "Item History" in manager_html

    def test_request_form_for_available_and_blocked_button_for_restricted_member(
        self, client, member, make_item
    ):
        avail = make_item(unique_number="CAM-030", status=ItemStatus.AVAILABLE)
        client.force_login(member)

        normal_html = client.get(reverse("items:detail", args=[avail.pk])).content.decode()
        assert "Request to rent (blocked)" not in normal_html
        assert "<form" in normal_html

        # Create an overdue On Loan rental to trigger rental_restriction_reason
        overdue_item = make_item(unique_number="TRI-099", status=ItemStatus.ON_LOAN)
        now = timezone.now()
        Rental.objects.create(
            item=overdue_item,
            member=member,
            status=RentalStatus.ON_LOAN,
            handed_over_at=now - timedelta(days=10),
            due_at=now - timedelta(days=2),
        )

        blocked_html = client.get(reverse("items:detail", args=[avail.pk])).content.decode()
        assert "Request to rent (blocked)" in blocked_html
