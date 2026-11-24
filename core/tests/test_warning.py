
from django.test import TestCase
from django.utils import timezone
from django.contrib.auth import get_user_model

from core.models import Warning, Rental, Item
from core.models.choices import WarningChannel, RentalStatus, RoleType


Member = get_user_model()


class WarningModelTests(TestCase):

    def setUp(self):
        self.manager = Member.objects.create_user(
            user_id="manager01",
            name="Test Manager",
            password="testpassword123",
            role=RoleType.MANAGER,
        )

        self.member = Member.objects.create_user(
            user_id="member01",
            name="Test Member",
            password="testpassword123",
            role=RoleType.MEMBER,
        )

        self.item = Item.objects.create(
            unique_number="ITEM-001",
            name="Basketball",
            type="Sports Equipment",
        )

        self.rental = Rental.objects.create(
            item=self.item,
            member=self.member,
            status=RentalStatus.RETURNED,
        )

        self.warning = Warning.objects.create(
            rental=self.rental,
            recipient=self.member,
            issued_by=self.manager,
            channel=WarningChannel.IN_PERSON,
            note="Equipment returned late",
        )

    def test_warning_has_required_fields(self):
        fields = [field.name for field in Warning._meta.get_fields()]

        self.assertIn("issued_at", fields)
        self.assertIn("note", fields)
        self.assertIn("recipient", fields)
        self.assertIn("rental", fields)
        self.assertIn("issued_by", fields)
        self.assertIn("channel", fields)

    def test_warning_creation(self):
        self.assertIsNotNone(self.warning.pk)
        self.assertTrue(Warning.objects.filter(pk=self.warning.pk).exists())

    def test_warning_issued_at_is_set(self):
        self.assertIsNotNone(self.warning.issued_at)
        self.assertLessEqual(self.warning.issued_at, timezone.now())

    def test_warning_note_is_saved(self):
        self.assertEqual(self.warning.note, "Equipment returned late")

    def test_warning_recipient_matches_rental_member(self):
        self.assertEqual(self.warning.recipient, self.warning.rental.member)

    def test_warning_issued_by_is_manager(self):
        self.assertEqual(self.warning.issued_by, self.manager)
        self.assertTrue(self.manager.is_staff)

    def test_warning_channel_is_valid(self):
        valid_channels = [choice[0] for choice in WarningChannel.choices]
        self.assertIn(self.warning.channel, valid_channels)

    def test_warning_string_representation(self):
        self.assertEqual(
            str(self.warning),
            f"Warning for rental #{self.rental.id}"
        )

