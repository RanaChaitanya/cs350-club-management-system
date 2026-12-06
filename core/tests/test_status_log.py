import pytest
from django.db import IntegrityError, connection, transaction

from core.models import StatusLog


@pytest.mark.django_db
def test_postgresql_status_log_accepts_inserts_but_rejects_edits_and_deletes():
    if connection.vendor != "postgresql":
        pytest.skip("The production append-only trigger runs on PostgreSQL.")

    log = StatusLog.objects.create(
        target_type=StatusLog.TargetType.ITEM, target_id=1, new_status="Available"
    )
    entries = StatusLog.objects.filter(pk=log.pk)
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        entries.update(reason="Changed after the fact")
    with pytest.raises(IntegrityError, match="append-only"), transaction.atomic():
        entries.delete()
    assert entries.get().reason is None
