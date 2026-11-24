from datetime import UTC, datetime

import pytest

from rentals.services import KST, RentalActionError, compute_due_at


@pytest.mark.parametrize(
    "handed_over_at",
    [datetime(2026, 10, 5, 10, tzinfo=KST), datetime(2026, 10, 4, 16, tzinfo=UTC)],
)
def test_default_due_date_uses_kst_calendar_date(handed_over_at):
    due_at = compute_due_at(handed_over_at=handed_over_at)

    assert due_at == datetime(2026, 10, 12, 23, 59, 59, tzinfo=KST)
    assert due_at.tzinfo is KST


@pytest.mark.parametrize(("days", "due_day"), [(1, 6), (14, 19)])
def test_due_date_accepts_rental_period_bounds(days, due_day):
    due_at = compute_due_at(handed_over_at=datetime(2026, 10, 5, 10, tzinfo=KST), days=days)

    assert due_at == datetime(2026, 10, due_day, 23, 59, 59, tzinfo=KST)


@pytest.mark.parametrize("days", [0, 15, True, False, 7.0, "7"])
def test_due_date_rejects_invalid_rental_periods(days):
    with pytest.raises(RentalActionError, match="must be between 1 and 14 days"):
        compute_due_at(handed_over_at=datetime(2026, 10, 5, 10, tzinfo=KST), days=days)
