from datetime import UTC, datetime

import pytest

from rentals.services import KST, RentalActionError, compute_due_at, days_late, days_until_due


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


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 10, 10, 10, tzinfo=KST), 2),
        (datetime(2026, 10, 12, 10, tzinfo=KST), 0),
        (datetime(2026, 10, 13, 0, 30, tzinfo=KST), -1),
        (datetime(2026, 10, 12, 15, 30, tzinfo=UTC), -1),
    ],
)
def test_days_until_due_uses_kst_calendar_dates(now, expected):
    due_at = datetime(2026, 10, 12, 23, 59, 59, tzinfo=KST)

    assert days_until_due(due_at, now=now) == expected


@pytest.mark.parametrize(
    ("requested_at", "expected"),
    [
        (datetime(2026, 10, 10, 10, tzinfo=KST), 0),
        (datetime(2026, 10, 12, 23, 59, 59, tzinfo=KST), 0),
        (datetime(2026, 10, 13, 0, 0, tzinfo=KST), 1),
        (datetime(2026, 10, 15, 9, tzinfo=KST), 3),
    ],
)
def test_days_late_judges_by_return_request_time(requested_at, expected):
    due_at = datetime(2026, 10, 12, 23, 59, 59, tzinfo=KST)

    assert days_late(due_at, requested_at=requested_at) == expected
