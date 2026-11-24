import importlib
from datetime import timedelta

import pytest
from django.utils import timezone

from core import scheduler
from core.models import ItemStatus, Rental, RentalStatus
from core.scheduler import JobRegistry
from rentals import jobs


def test_expire_pickups_job_runs_every_five_minutes(monkeypatch):
    fresh = JobRegistry()
    monkeypatch.setattr(scheduler, "registry", fresh)

    importlib.reload(jobs)

    [job] = fresh.jobs
    assert job.name == "rentals.jobs.expire_pickups"
    assert job.interval == timedelta(minutes=5)


@pytest.mark.django_db
def test_expire_pickups_job_expires_ended_pickups(member, make_item):
    now = timezone.now()
    rental = Rental.objects.create(
        member=member,
        item=make_item(status=ItemStatus.AWAITING_HANDOVER),
        status=RentalStatus.APPROVED,
        pickup_expires_at=now - timedelta(minutes=1),
    )

    jobs.expire_pickups(now)

    rental.refresh_from_db()
    rental.item.refresh_from_db()
    assert rental.status == RentalStatus.PICKUP_EXPIRED
    assert rental.item.status == ItemStatus.AVAILABLE
