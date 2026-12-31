"""What happens to meals: analysis in the background, totals, limits."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, func, update
from sqlmodel import Session, col, delete, select
from starlette.concurrency import run_in_threadpool

from app import body, habits, nutrients, scoring, summary
from app.ai import AiError, Analysis, Coach, Habits, OpenRouter
from app.config import Settings
from app.models import AiCall, CoachPlan, Meal, MealItem, Photo, Profile, now

log = logging.getLogger("tellerblick")

# Longer than three attempts of 90 seconds: the instance that analyzed the meal is gone.
STALE_AFTER = timedelta(minutes=6)


class LimitReached(AiError):
    pass


def guess_meal_type(moment: datetime, tz: ZoneInfo) -> str:
    hour = moment.astimezone(tz).hour
    if 4 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 15:
        return "lunch"
    if 17 <= hour < 22:
        return "dinner"
    return "snack"


def get_profile(session: Session, user: str) -> Profile:
    return session.get(Profile, user) or Profile(user=user)


def items_of(session: Session, meals: Sequence[Meal]) -> list[MealItem]:
    ids = [m.id for m in meals]
    if not ids:
        return []
    return list(
        session.exec(select(MealItem).where(col(MealItem.meal_id).in_(ids)).order_by(col(MealItem.id)))
    )


def refresh_totals(session: Session, meal: Meal) -> None:
    """After any change of the items."""
    session.flush()
    items = items_of(session, [meal])
    meal.nutrients = nutrients.add([nutrients.scale(i.per_100g, i.grams) for i in items])
    score = scoring.score(items)
    meal.score = score.value if score else None
    session.add(meal)


def expire_stale(session: Session, user: str) -> None:
    """An instance that is stopped during an analysis never finishes it: offer the retry button instead."""
    session.exec(
        update(Meal)
        .where(
            col(Meal.user) == user,
            col(Meal.status) == "pending",
            col(Meal.status_at) < now() - STALE_AFTER,
        )
        .values(status="failed", error="Die Analyse wurde unterbrochen. Bitte noch einmal starten.")
    )
    session.commit()


def calls_today(session: Session, user: str, tz: ZoneInfo) -> int:
    start, _ = summary.day_bounds(summary.local_day(now(), tz), tz)
    query = (
        select(func.count()).select_from(AiCall).where(AiCall.user == user, col(AiCall.created_at) >= start)
    )
    return session.exec(query).one()


def book_call(session: Session, settings: Settings, user: str, kind: str, note: str = "") -> AiCall:
    """Booked before the request, so parallel uploads cannot slip past the limit."""
    if calls_today(session, user, settings.tz) >= settings.max_analyses_per_day:
        raise LimitReached(f"Das Tageslimit von {settings.max_analyses_per_day} KI-Anfragen ist erreicht.")
    call = AiCall(user=user, kind=kind, model=settings.model_for(note), ok=False)
    session.add(call)
    session.commit()
    session.refresh(call)
    return call


def _finish_call(session: Session, call_id: int, cost: float) -> None:
    call = session.get(AiCall, call_id)
    if call:
        call.ok = True
        call.cost_usd = cost
        session.add(call)


def _start(
    engine: Engine, settings: Settings, meal_id: int
) -> tuple[int, bytes | None, str, Profile, Habits] | None:
    with Session(engine) as session:
        meal = session.get(Meal, meal_id)
        if meal is None:
            return None
        call = book_call(session, settings, meal.user, "meal", meal.note)
        photo = session.get(Photo, meal_id)
        profile = get_profile(session, meal.user)
        known = Habits(habits.portions(session, meal.user), habits.chosen_foods(session, meal.user))
        return call.id or 0, photo.full if photo else None, meal.note, profile, known


def _store(
    engine: Engine, settings: Settings, meal_id: int, call_id: int, result: Analysis, cost: float
) -> None:
    with Session(engine) as session:
        _finish_call(session, call_id, cost)
        meal = session.get(Meal, meal_id)
        if meal is None:  # deleted in the meantime
            session.commit()
            return
        session.exec(delete(MealItem).where(col(MealItem.meal_id) == meal_id))
        for item in result.items:
            session.add(MealItem(meal_id=meal_id, **item.__dict__))
        meal.title = result.title
        meal.summary = result.summary
        meal.tip = result.tip
        meal.confidence = result.confidence
        meal.model = settings.model_for(meal.note)
        meal.status, meal.status_at, meal.error = "done", now(), ""
        refresh_totals(session, meal)
        session.commit()


def _fail(engine: Engine, meal_id: int, message: str) -> None:
    with Session(engine) as session:
        meal = session.get(Meal, meal_id)
        if meal is None:
            return
        meal.status, meal.status_at, meal.error = "failed", now(), message
        session.add(meal)
        session.commit()


async def analyze_meal(engine: Engine, settings: Settings, ai: OpenRouter, meal_id: int) -> None:
    """Runs after the upload was answered: the picture is safe in the database whatever happens here."""
    try:
        started = await run_in_threadpool(_start, engine, settings, meal_id)
        if started is None:
            return
        call_id, photo, note, profile, known = started
        result, cost = await ai.analyze(photo, note, profile.diet, profile.avoid, known)
        await run_in_threadpool(_store, engine, settings, meal_id, call_id, result, cost)
    except AiError as exc:
        log.warning("meal %s: %s", meal_id, exc)
        await run_in_threadpool(_fail, engine, meal_id, str(exc))
    except Exception:
        log.exception("meal %s: analysis failed", meal_id)
        await run_in_threadpool(_fail, engine, meal_id, "Unerwarteter Fehler bei der Analyse.")


def day_data(
    session: Session, user: str, first: date, last: date, tz: ZoneInfo
) -> tuple[list[Meal], list[MealItem]]:
    start, _ = summary.day_bounds(first, tz)
    _, end = summary.day_bounds(last, tz)
    meals = list(
        session.exec(
            select(Meal)
            .where(Meal.user == user, col(Meal.eaten_at) >= start, col(Meal.eaten_at) < end)
            .order_by(col(Meal.eaten_at))
        )
    )
    return meals, items_of(session, [m for m in meals if m.status == "done"])


def coach_situation(session: Session, user: str, today: date, tz: ZoneInfo) -> dict[str, object]:
    """What the model gets to know: numbers, dishes and diet, no name and no body data."""
    profile = get_profile(session, user)
    meals, items = day_data(session, user, today, today, tz)
    burned = body.burned_by_day(session, user, today - timedelta(days=6), today)
    day = summary.day_summary(today, today, meals, items, profile, burned.get(today, 0))
    week_meals, week_items = day_data(session, user, today - timedelta(days=6), today, tz)
    monday = today - timedelta(days=6)
    week = summary.week_summary(monday, today, week_meals, week_items, profile, tz, burned)

    def compact(gaps: object) -> list[str]:
        return [f"{g['label']}: {g['percent']} %" for g in gaps]  # type: ignore[attr-defined]

    remaining = {
        r["label"]: round(float(r["target"]) - float(r["amount"]))  # type: ignore[arg-type]
        for r in day["nutrients"]  # type: ignore[attr-defined]
        if r["key"] in ("kcal", "protein", "fiber")
    }
    return {
        "uhrzeit": now().astimezone(tz).strftime("%H:%M"),
        "ernaehrungsweise": {"omnivore": "Mischkost", "vegetarian": "vegetarisch", "vegan": "vegan"}[
            profile.diet
        ],
        "unvertraeglichkeiten_und_abneigungen": profile.avoid or "keine",
        "heute_gegessen": [m.title for m in meals if m.status == "done"],
        "heute_noch_offen": remaining,
        "luecken_heute_prozent_vom_ziel": compact(day["advice"]["gaps"])[:8],  # type: ignore[index]
        "luecken_letzte_7_tage": compact(week["advice"]["gaps"])[:8],  # type: ignore[index]
        "zu_viel_letzte_7_tage": compact(week["advice"]["limits"]),  # type: ignore[index]
    }


def save_plan(session: Session, user: str, day: date, call_id: int, coach: Coach, cost: float) -> CoachPlan:
    _finish_call(session, call_id, cost)
    plan = session.exec(select(CoachPlan).where(CoachPlan.user == user, CoachPlan.day == day)).first()
    plan = plan or CoachPlan(user=user, day=day)
    plan.intro, plan.ideas, plan.created_at = coach.intro, coach.ideas, now()
    session.add(plan)
    session.commit()
    session.refresh(plan)
    return plan
