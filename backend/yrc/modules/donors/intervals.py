import calendar
from datetime import date, datetime
from zoneinfo import ZoneInfo

TRACKING_LABEL = "Organizational donation tracking estimate — not medical eligibility or clearance."


def organization_today() -> date:
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def add_calendar_months(day: date, months: int) -> date:
    if months <= 0:
        raise ValueError("Positive interval required")
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def tracking(last: date | None, category: str | None, months: int | None,
             today: date | None = None) -> dict:
    today = today or organization_today()
    estimated = add_calendar_months(last, months) if last and months and category != "UNSPECIFIED" \
        else None
    return {"last_donation_date": last,
            "days_since_last_donation": (today - last).days if last else None,
            "interval_months": months, "estimated_next_date": estimated,
            "estimate_available": estimated is not None,
            "remaining_days": max(0, (estimated - today).days) if estimated else None,
            "tracking_label": TRACKING_LABEL}
