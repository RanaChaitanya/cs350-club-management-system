from django.core.management.base import BaseCommand

from core.retention import enforce_retention


class Command(BaseCommand):
    help = "Clear expired contact numbers and remove expired handover and check-in images."

    def handle(self, *args, **options):
        contacts, photos = enforce_retention()
        self.stdout.write(f"Cleared {contacts} expired contact numbers and purged {photos} photos.")
