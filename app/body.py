"""Weight and sport: history, trend and what an activity burns."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

from sqlmodel import Session, col, select

from app.models import Profile, Sport, Weight

# Metabolic equivalents (Compendium of Physical Activities, moderate pace)
SPORTS: dict[str, tuple[str, float]] = {
    "walk": ("Spazieren", 3.5),
    "hike": ("Wandern", 6.0),
    "run": ("Laufen", 9.0),
    "bike": ("Radfahren", 7.0),
    "swim": ("Schwimmen", 6.0),
    "strength": ("Krafttraining", 5.0),
    "yoga": ("Yoga", 2.8),
    "dance": ("Tanzen", 5.0),
    "ball": ("Ballsport", 7.0),
    "climb": ("Klettern", 7.0),
    "garden": ("Gartenarbeit", 3.8),
    "other": ("Anderes", 5.0),
}
TREND_DAYS = 28
KCAL_PER_KG = 7700


def burned(kind: str, minutes: int, weight_kg: float) -> int:
    """Only what comes on top: lying on the sofa for that hour is already part of the daily target."""
    return round((SPORTS[kind][1] - 1) * weight_kg * minutes / 60)


def burned_by_day(session: Session, user: str, first: date, last: date) -> dict[date, int]:
    result: dict[date, int] = {}
    for entry in sports_between(session, user, first, last):
        result[entry.day] = result.get(entry.day, 0) + entry.kcal
    return result


def sports_between(session: Session, user: str, first: date, last: date) -> list[Sport]:
    query = select(Sport).where(Sport.user == user, col(Sport.day) >= first, col(Sport.day) <= last)
    return list(session.exec(query.order_by(col(Sport.day), col(Sport.id))))


def sport_out(entry: Sport) -> dict[str, object]:
    return entry.model_dump(exclude={"user", "created_at"}) | {"label": SPORTS[entry.kind][0]}


def weights(session: Session, user: str, since: date | None = None) -> list[Weight]:
    query = select(Weight).where(Weight.user == user).order_by(col(Weight.day))
    return list(session.exec(query.where(col(Weight.day) >= since) if since else query))


def save_weight(session: Session, user: str, day: date, kg: float) -> None:
    """One value per day. The newest one is the weight the daily target is calculated with."""
    entry = session.exec(select(Weight).where(Weight.user == user, Weight.day == day)).first()
    entry = entry or Weight(user=user, day=day, kg=kg)
    entry.kg = kg
    session.add(entry)
    session.flush()
    use_newest(session, user)


def use_newest(session: Session, user: str) -> None:
    newest = session.exec(select(Weight).where(Weight.user == user).order_by(col(Weight.day).desc())).first()
    if newest is None:
        return
    profile = session.get(Profile, user) or Profile(user=user)
    profile.weight_kg = newest.kg
    session.add(profile)


def trend(entries: Sequence[Weight], today: date) -> float | None:
    """Kilograms per week, the slope of a straight line through the last four weeks. Single days say nothing: water
    and salt move the scale by more than a kilogram."""
    recent = [e for e in entries if e.day > today - timedelta(days=TREND_DAYS)]
    if len(recent) < 3 or (recent[-1].day - recent[0].day).days < 7:
        return None
    x = [(e.day - recent[0].day).days for e in recent]
    y = [e.kg for e in recent]
    mean_x, mean_y = sum(x) / len(x), sum(y) / len(y)
    slope = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y, strict=True))
    return round(slope / sum((a - mean_x) ** 2 for a in x) * 7, 2)


def goal_day(current: float, goal: float | None, per_week: float | None, today: date) -> date | None:
    """When the goal is reached at this pace; None when it is not getting closer or takes years."""
    if goal is None or not per_week or abs(per_week) < 0.05 or (goal - current) * per_week <= 0:
        return None
    weeks = (goal - current) / per_week
    return today + timedelta(days=round(weeks * 7)) if weeks <= 104 else None
