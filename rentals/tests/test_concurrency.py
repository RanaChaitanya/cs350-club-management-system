from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connection, connections

from core.models import ItemStatus, Rental, RentalStatus, RoleType
from rentals.services import RentalActionError, approve_rental, request_rental


@pytest.mark.django_db(transaction=True)
def test_only_one_of_ten_simultaneous_approvals_succeeds(item, make_member):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row-level locks.")

    requests = [request_rental(member=make_member(), item_id=item.pk) for _ in range(10)]
    managers = [make_member(role=RoleType.MANAGER) for _ in requests]
    barrier = Barrier(len(requests), timeout=15)

    def approve(rental, manager):
        try:
            barrier.wait()
            return approve_rental(rental_id=rental.pk, manager=manager)
        except RentalActionError as error:
            return error
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(requests)) as executor:
        results = list(executor.map(approve, requests, managers))

    assert sum(isinstance(result, Rental) for result in results) == 1
    errors = [result for result in results if isinstance(result, RentalActionError)]
    assert len(errors) == 9
    assert all(RentalStatus.REJECTED in error.message for error in errors)
    assert item.rentals.filter(status=RentalStatus.APPROVED).count() == 1
    assert item.rentals.filter(status=RentalStatus.REJECTED).count() == 9
    item.refresh_from_db()
    assert item.status == ItemStatus.AWAITING_HANDOVER
