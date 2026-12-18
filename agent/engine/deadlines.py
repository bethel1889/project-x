"""Claim and evidence deadlines. All datetimes are UTC."""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta

from engine.compensation import rules


def add_months(moment: datetime, months: int) -> datetime:
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def claim_deadline(trip_end: datetime) -> datetime:
    return add_months(trip_end, rules()["EU"]["deadline_months"])


def db_fallback_deadline(trip_end: datetime) -> datetime:
    """DB says it still accepts claims up to 12 months. The screen shows 3 months first."""
    return add_months(trip_end, rules()["DE"]["fallback_deadline_months"])


def evidence_deadline(trip_end: datetime) -> datetime:
    """ÖBB online delay confirmation, up to 7 days after the trip."""
    return trip_end + timedelta(days=rules()["AT"]["evidence_days"])


def reminder_at(deadline: datetime) -> tuple[datetime, datetime]:
    return deadline - timedelta(days=14), deadline - timedelta(days=3)
