"""Database tables. Pictures live in the database too, so the app itself keeps no state."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import JSON, Column, DateTime, LargeBinary, UniqueConstraint
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """Always UTC with a time zone, also on SQLite (which forgets it)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: object) -> datetime | None:
        return value.astimezone(UTC) if value else None

    def process_result_value(self, value: datetime | None, dialect: object) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Profile(SQLModel, table=True):
    user: str = Field(primary_key=True, max_length=120)
    sex: str = "x"  # m, f, x
    birth_year: int = 1990
    birth_date: date | None = None  # when known it wins over the year
    height_cm: float = 172
    weight_kg: float = 72
    activity: str = "medium"  # low, medium, high
    goal: str = "keep"  # lose, keep, gain
    diet: str = "omnivore"  # omnivore, vegetarian, vegan
    avoid: str = ""  # allergies and dislikes, free text
    kcal_target: int | None = None


class Meal(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("user", "client_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user: str = Field(index=True, max_length=120)
    client_id: str = Field(max_length=64)  # chosen by the phone: an upload sent twice stays one meal
    eaten_at: datetime = Field(sa_column=Column(UtcDateTime, nullable=False, index=True))
    created_at: datetime = Field(default_factory=now, sa_column=Column(UtcDateTime, nullable=False))
    meal_type: str = "snack"  # breakfast, lunch, dinner, snack
    status: str = "pending"  # pending, done, failed
    status_at: datetime = Field(default_factory=now, sa_column=Column(UtcDateTime, nullable=False))
    error: str = ""
    title: str = ""
    note: str = ""  # what the user typed
    summary: str = ""
    tip: str = ""
    confidence: float = 0.0
    model: str = ""
    favorite: bool = False
    has_photo: bool = False
    # Totals of the items, kept here so that filtering and overviews do not need the items
    nutrients: dict[str, float] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    score: int | None = Field(default=None, index=True)


class MealItem(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    meal_id: int = Field(foreign_key="meal.id", index=True, ondelete="CASCADE")
    name: str
    grams: float
    category: str = "other"
    nova: int = 1  # degree of processing, 1 (raw) to 4 (ultra processed)
    per_100g: dict[str, float] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))


class Photo(SQLModel, table=True):
    meal_id: int = Field(primary_key=True, foreign_key="meal.id", ondelete="CASCADE")
    full: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    thumb: bytes = Field(sa_column=Column(LargeBinary, nullable=False))


class AiCall(SQLModel, table=True):
    """Every request to the model: the daily limit counts these and the settings page shows the cost."""

    id: int | None = Field(default=None, primary_key=True)
    user: str = Field(index=True, max_length=120)
    created_at: datetime = Field(
        default_factory=now, sa_column=Column(UtcDateTime, nullable=False, index=True)
    )
    kind: str = "meal"  # meal, coach
    model: str = ""
    cost_usd: float = 0.0
    ok: bool = True


class CoachPlan(SQLModel, table=True):
    """Meal ideas for one day; stored, so that looking at them again costs nothing."""

    __table_args__ = (UniqueConstraint("user", "day"),)

    id: int | None = Field(default=None, primary_key=True)
    user: str = Field(index=True, max_length=120)
    day: date
    created_at: datetime = Field(default_factory=now, sa_column=Column(UtcDateTime, nullable=False))
    intro: str = ""
    ideas: list[dict[str, object]] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
