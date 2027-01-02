"""Private weekly measures report, built around Wednesday publication (Lagos).

Counts only, no names or addresses. Any audience group smaller than five is
combined with the other small groups; if the combined group is still under
five it is shown as "Fewer than 5".
"""

from datetime import date, datetime, time, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.hub.models import HubForwardVisit, HubSubscriber, SubscriberStatus
from app.hub.timeutil import LAGOS, edition_week

MIN_GROUP = 5
TARGET_CONFIRMED = 100
TARGET_5M_PLUS = 40

INVESTOR_TYPES = {
    "individual": "Individual",
    "cooperative": "Cooperative",
    "company_treasury": "Company treasury",
    "other_institution": "Other institution",
}
SIZE_BANDS = {
    "under_5m": "Under ₦5m",
    "5m_25m": "₦5m to ₦25m",
    "25m_100m": "₦25m to ₦100m",
    "over_100m": "Over ₦100m",
}


def combine_small(counts: dict[str, int], labels: dict[str, str]) -> list[dict]:
    big = [{"group": labels.get(k, k), "count": n} for k, n in counts.items() if n >= MIN_GROUP]
    small_total = sum(n for n in counts.values() if 0 < n < MIN_GROUP)
    if small_total:
        big.append({"group": "Other groups combined (each under 5)",
                    "count": small_total if small_total >= MIN_GROUP else "Fewer than 5"})
    return big


def _lagos_range(start: date, end: date) -> tuple[datetime, datetime]:
    lo = datetime.combine(start, time.min, LAGOS).astimezone(timezone.utc)
    hi = datetime.combine(end, time.max, LAGOS).astimezone(timezone.utc)
    return lo, hi


def measures(db: Session, edition_date: date) -> dict:
    week_start, week_end = edition_week(edition_date)
    lo, hi = _lagos_range(week_start, week_end)
    confirmed = db.scalars(select(HubSubscriber).where(HubSubscriber.status == SubscriberStatus.CONFIRMED)).all()
    by_type: dict[str, int] = {}
    by_size: dict[str, int] = {}
    for s in confirmed:
        by_type[s.investor_type] = by_type.get(s.investor_type, 0) + 1
        by_size[s.investment_size] = by_size.get(s.investment_size, 0) + 1
    five_plus = sum(n for k, n in by_size.items() if k != "under_5m")

    def count(stmt):
        return db.scalar(stmt) or 0

    new_confirmed = count(select(func.count()).select_from(HubSubscriber).where(
        HubSubscriber.confirmed_at >= lo, HubSubscriber.confirmed_at <= hi))
    unsubscribes = count(select(func.count()).select_from(HubSubscriber).where(
        HubSubscriber.unsubscribed_at >= lo, HubSubscriber.unsubscribed_at <= hi))
    forward_visits = count(select(func.count()).select_from(HubForwardVisit).where(
        HubForwardVisit.created_at >= lo, HubForwardVisit.created_at <= hi))
    forward_confirmed = count(select(func.count()).select_from(HubSubscriber).where(
        HubSubscriber.referred_by_code.is_not(None), HubSubscriber.confirmed_at >= lo, HubSubscriber.confirmed_at <= hi))

    def small(n: int):
        return n if n == 0 or n >= MIN_GROUP else "Fewer than 5"

    return {
        "edition_date": edition_date.isoformat(),
        "week": {"from": week_start.isoformat(), "to": week_end.isoformat(), "timezone": "Africa/Lagos"},
        "confirmed_subscribers": small(len(confirmed)),
        "by_investor_type": combine_small(by_type, INVESTOR_TYPES),
        "by_size_band": combine_small(by_size, SIZE_BANDS),
        "confirmed_5m_plus": small(five_plus),
        "new_confirmed_this_week": small(new_confirmed),
        "unsubscribes_this_week": small(unsubscribes),
        "forwarded_link_visits_this_week": forward_visits,
        "confirmed_from_forwarded_links_this_week": small(forward_confirmed),
        "opens_and_clicks": "Not available: sending is switched off",
        "target": {"confirmed": TARGET_CONFIRMED, "confirmed_5m_plus": TARGET_5M_PLUS},
    }
