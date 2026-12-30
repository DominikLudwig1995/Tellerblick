"""Health score 0 to 100 of a meal or a whole day.

Deliberately plain arithmetic instead of a number from the language model: the same food always gets the same
score, and every point can be explained to the user (`reasons`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from app import nutrients

CATEGORIES = (
    "vegetable", "fruit", "legume", "nut", "wholegrain", "starch", "dairy", "egg", "meat", "fish",
    "fat", "sweet", "snack", "drink", "alcohol", "other",
)  # fmt: skip
PLANTS = {"vegetable", "fruit", "legume", "nut"}
# More fat than this (g per 100 g) means deep-fried or a lot of added fat: fries, croissant, falafel
GREASY = {"starch": 8.0, "wholegrain": 12.0, "legume": 13.0}

GRADES = (
    (80, "sehr gesund"),
    (65, "gesund"),
    (50, "ausgewogen"),
    (35, "eher ungesund"),
    (0, "ungesund"),
)


class ItemLike(Protocol):
    grams: float
    category: str
    nova: int
    per_100g: dict[str, float]


@dataclass
class Score:
    value: int
    grade: str
    reasons: list[dict[str, object]] = field(default_factory=list)


def grade(value: int) -> str:
    return next(name for limit, name in GRADES if value >= limit)


def _free_sugar(item: ItemLike) -> float:
    """Sugar in whole fruit and vegetables does not count, half of it in dairy (lactose)."""
    weight = {"fruit": 0.0, "vegetable": 0.0, "dairy": 0.5}.get(item.category, 1.0)
    return weight * item.per_100g.get("sugar", 0) * item.grams / 100


def _greasy(item: ItemLike) -> bool:
    return item.per_100g.get("fat", 0) >= GREASY.get(item.category, 1000)


def score(items: Sequence[ItemLike]) -> Score | None:
    """None when there is nothing to judge."""
    items = [i for i in items if i.grams > 0]
    if not items:
        return None
    total = nutrients.add([nutrients.scale(i.per_100g, i.grams) for i in items])
    kcal = total["kcal"]
    alcohol = any(i.category == "alcohol" for i in items)
    if kcal < 40:
        # water, tea, black coffee: nothing to divide by
        value = 60 if alcohol else 85
        return Score(value, grade(value), [{"text": "Kaum Kalorien", "points": 0}])

    solid = [i for i in items if i.category not in ("drink", "alcohol")]
    solid_grams = sum(i.grams for i in solid)
    plant_share = (
        sum(i.grams for i in solid if i.category in PLANTS and not _greasy(i)) / solid_grams
        if solid_grams
        else 0.0
    )
    solid_kcal = sum(i.per_100g.get("kcal", 0) * i.grams / 100 for i in solid)
    density = solid_kcal / solid_grams if solid_grams else 0.0
    ultra = sum(i.per_100g.get("kcal", 0) * i.grams / 100 for i in items if i.nova >= 4) / kcal
    greasy = sum(i.per_100g.get("kcal", 0) * i.grams / 100 for i in items if _greasy(i)) / kcal
    # A cappuccino is mostly milk fat by energy, but there is hardly any of it.
    small = min(1.0, max(0.4, kcal / 250))
    # Cheese and salt weigh less in a bowl full of vegetables than on their own.
    plants = 1 - plant_share / 2
    sugar_pct = sum(_free_sugar(i) for i in items) * 4 / kcal * 100
    sat_pct = total["sat_fat"] * 9 / kcal * 100
    protein_pct = total["protein"] * 4 / kcal * 100
    fiber = total["fiber"] / kcal * 1000
    # Salt needs a minimum of energy as the base, otherwise a clear soup looks like poison.
    salt = total["salt"] / max(kcal, 300) * 1000

    def above(value: float, limit: float, factor: float, cap: float) -> float:
        return -min(cap, max(0.0, value - limit) * factor)

    parts = [
        ("Viele Ballaststoffe", min(20.0, fiber / 14 * 20)),
        ("Viel Gemüse, Obst oder Hülsenfrüchte", min(25.0, plant_share * 35)),
        ("Gute Eiweißquelle", min(10.0, protein_pct / 20 * 10)),
        ("Viel Zucker", above(sugar_pct, 10, 0.8, 25) * small),
        ("Viele gesättigte Fette", above(sat_pct, 10, 1.2, 20) * small * plants),
        ("Viel Salz", above(salt, 3, 4, 15) * plants),
        ("Stark verarbeitet", -25 * min(1.0, ultra)),
        ("Frittiert oder sehr fettig", -20 * greasy),
        ("Hohe Energiedichte", above(density, 2.25, 5, 10)),
        ("Alkohol", -15.0 if alcohol else 0.0),
    ]
    value = round(max(0.0, min(100.0, 45 + sum(p for _, p in parts))))
    # Only what really moved the score is worth telling; "a lot of fiber" needs more than a pizza has.
    reasons = [
        {"text": t, "points": round(p)}
        for t, p in parts
        if p <= -3 or p >= (7 if t == "Gute Eiweißquelle" else 12)
    ]
    reasons.sort(key=lambda r: -abs(int(r["points"])))
    return Score(value, grade(value), reasons)
