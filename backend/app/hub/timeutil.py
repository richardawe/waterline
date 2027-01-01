"""Lagos time helpers. Every hub date (opening, closing, archive, the
weekly edition) is a calendar date in Africa/Lagos."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LAGOS = ZoneInfo("Africa/Lagos")

# The tracker publishes every Wednesday, after the Treasury bill auction.
EDITION_WEEKDAY = 2  # Monday is 0
EDITION_WEEKDAY_NAME = "Wednesday"
EDITION_TIMING = "after the Treasury bill auction, Lagos time"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def lagos_today(now: datetime | None = None) -> date:
    now = now or utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(LAGOS).date()


def next_edition_date(today: date) -> date:
    """The next Wednesday on or after `today` (Lagos date)."""
    return today + timedelta(days=(EDITION_WEEKDAY - today.weekday()) % 7)


def edition_week(edition_date: date) -> tuple[date, date]:
    """The seven Lagos days that end the day before an edition (Wednesday
    to Tuesday), used by the weekly measures report."""
    return edition_date - timedelta(days=7), edition_date - timedelta(days=1)
