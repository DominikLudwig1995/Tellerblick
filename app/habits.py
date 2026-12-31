"""What the app learned about a person: usual portions, corrected foods and dishes that come back.

Everything is derived from the diary, nothing is stored twice: deleting a meal also deletes what was learned from it.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from statistics import median

from sqlmodel import Session, col, func, select

from app import foods
from app.models import Meal, MealItem, now

MEMORY = timedelta(days=180)
LAST = 5  # habits change: only the newest corrections count
MAX_PORTIONS = 25


def portions(session: Session, user: str) -> list[dict[str, object]]:
    """Amounts the person set by hand, the most frequent first."""
    query = (
        select(MealItem.name, MealItem.grams)
        .join(Meal, col(Meal.id) == col(MealItem.meal_id))
        .where(Meal.user == user, col(MealItem.corrected).is_(True), col(Meal.eaten_at) >= now() - MEMORY)
        .order_by(col(Meal.eaten_at).desc(), col(MealItem.id).desc())
    )
    groups: dict[tuple[str, ...], list[tuple[str, float]]] = defaultdict(list)
    for name, grams in session.exec(query):
        groups[tuple(sorted(foods.words(name)))].append((name, grams))
    ranked = sorted(groups.values(), key=lambda g: -len(g))[:MAX_PORTIONS]
    return [
        {"name": g[0][0], "grams": round(median(v for _, v in g[:LAST])), "count": len(g)} for g in ranked
    ]


def chosen_foods(session: Session, user: str) -> dict[tuple[str, ...], str]:
    """Words of the name the model used, and the food the person picked instead. The newest choice wins."""
    query = (
        select(MealItem.recognized, MealItem.food_code)
        .join(Meal, col(Meal.id) == col(MealItem.meal_id))
        .where(Meal.user == user, col(MealItem.recognized).is_not(None))
        .order_by(col(Meal.eaten_at), col(MealItem.id))
    )
    return {tuple(sorted(foods.words(name or ""))): code or "" for name, code in session.exec(query)}


def dishes(session: Session, user: str, limit: int = 6) -> list[dict[str, object]]:
    """Eaten at least twice in the last weeks; entering one again needs no analysis."""
    query = (
        select(Meal.title, func.count(), func.max(Meal.id))
        .where(Meal.user == user, Meal.status == "done", col(Meal.eaten_at) >= now() - MEMORY)
        .group_by(Meal.title)
        .having(func.count() > 1)
        .order_by(func.count().desc(), func.max(Meal.id).desc())
        .limit(limit)
    )
    found = {newest: count for _, count, newest in session.exec(query)}
    if not found:
        return []
    meals = {m.id: m for m in session.exec(select(Meal).where(col(Meal.id).in_(found)))}
    grams: Counter[int] = Counter()
    for item in session.exec(select(MealItem).where(col(MealItem.meal_id).in_(found))):
        grams[item.meal_id] += round(item.grams)
    return [
        {
            "id": meal_id,
            "title": meals[meal_id].title,
            "count": count,
            "grams": grams[meal_id],
            "kcal": round(meals[meal_id].nutrients.get("kcal", 0)),
            "has_photo": meals[meal_id].has_photo,
        }
        for meal_id, count in found.items()
    ]
