"""Nutrients the app tracks, daily reference values and foods that provide them.

The reference values follow the D-A-CH values for healthy adults (rounded). They are a guide for a food diary,
not medical advice, and everything derived from a photo is an estimate anyway.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol

Kind = Literal["target", "min", "max", "info"]
Group = Literal["energy", "macro", "vitamin", "mineral"]
Diet = Literal["omnivore", "vegetarian", "vegan"]

ACTIVITY = {"low": 1.4, "medium": 1.6, "high": 1.8}
GOAL_KCAL = {"lose": -400, "keep": 0, "gain": 300}


@dataclass(frozen=True)
class Food:
    name: str
    diet: Diet = "vegan"  # the strictest diet that may still eat it


@dataclass(frozen=True)
class Nutrient:
    key: str
    label: str
    unit: str
    group: Group
    kind: Kind  # target: hit it, min: reach it, max: stay below it, info: no judgement
    max_per_100g: float  # physically plausible upper bound, protects against model nonsense
    male: float = 0.0
    female: float = 0.0
    foods: tuple[Food, ...] = ()
    note: str = ""


def _v(*names: str) -> tuple[Food, ...]:
    return tuple(Food(n) for n in names)


def _veg(*names: str) -> tuple[Food, ...]:
    return tuple(Food(n, "vegetarian") for n in names)


def _omni(*names: str) -> tuple[Food, ...]:
    return tuple(Food(n, "omnivore") for n in names)


# Rows with male = 0 are calculated from the profile (see targets()).
NUTRIENTS: tuple[Nutrient, ...] = (
    Nutrient("kcal", "Energie", "kcal", "energy", "target", 900),
    Nutrient(
        "protein",
        "Eiweiß",
        "g",
        "macro",
        "min",
        95,
        foods=_v("Linsen", "Tofu", "Kichererbsen") + _veg("Magerquark", "Eier") + _omni("Hähnchenbrust"),
    ),
    Nutrient("carbs", "Kohlenhydrate", "g", "macro", "info", 100),
    Nutrient(
        "sugar",
        "Zucker",
        "g",
        "macro",
        "max",
        100,
        note="Süßgetränke und Süßes durch Wasser, Obst oder Naturjoghurt ersetzen.",
    ),
    Nutrient("fat", "Fett", "g", "macro", "info", 100),
    Nutrient(
        "sat_fat",
        "Gesättigte Fette",
        "g",
        "macro",
        "max",
        95,
        note="Öfter Raps- oder Olivenöl statt Butter, weniger Wurst und fettes Gebäck.",
    ),
    Nutrient(
        "fiber",
        "Ballaststoffe",
        "g",
        "macro",
        "min",
        60,
        30,
        30,
        foods=_v("Haferflocken", "Vollkornbrot", "Linsen", "Beeren", "Brokkoli"),
    ),
    Nutrient(
        "salt",
        "Salz",
        "g",
        "macro",
        "max",
        100,
        6,
        6,
        note="Fertiggerichte, Wurst und Käse sparsam, mit Kräutern statt Salz würzen.",
    ),
    Nutrient(
        "omega3",
        "Omega 3",
        "g",
        "macro",
        "min",
        60,
        foods=_v("Leinsamen", "Walnüsse", "Rapsöl") + _omni("Lachs", "Hering"),
    ),
    Nutrient(
        "vit_a",
        "Vitamin A",
        "µg",
        "vitamin",
        "min",
        30000,
        850,
        700,
        foods=_v("Karotten", "Süßkartoffel", "Grünkohl", "Kürbis"),
    ),
    Nutrient(
        "vit_b1",
        "Vitamin B1",
        "mg",
        "vitamin",
        "min",
        30,
        1.2,
        1.0,
        foods=_v("Haferflocken", "Erbsen", "Sonnenblumenkerne") + _omni("Schweinefilet"),
    ),
    Nutrient(
        "vit_b2",
        "Vitamin B2",
        "mg",
        "vitamin",
        "min",
        30,
        1.4,
        1.1,
        foods=_veg("Milch", "Joghurt", "Eier") + _v("Mandeln", "Champignons"),
    ),
    Nutrient(
        "vit_b6",
        "Vitamin B6",
        "mg",
        "vitamin",
        "min",
        30,
        1.6,
        1.4,
        foods=_v("Bananen", "Kartoffeln", "Walnüsse", "Kichererbsen") + _omni("Lachs"),
    ),
    Nutrient(
        "vit_b12",
        "Vitamin B12",
        "µg",
        "vitamin",
        "min",
        200,
        4.0,
        4.0,
        foods=_veg("Käse", "Eier", "Milch")
        + _omni("Hering", "Rindfleisch")
        + _v("Angereicherter Pflanzendrink"),
        note="Bei rein pflanzlicher Ernährung ist ein Präparat nötig.",
    ),
    Nutrient(
        "vit_c",
        "Vitamin C",
        "mg",
        "vitamin",
        "min",
        3000,
        110,
        95,
        foods=_v("Paprika", "Brokkoli", "Kiwi", "Orangen", "Erdbeeren"),
    ),
    Nutrient(
        "vit_d",
        "Vitamin D",
        "µg",
        "vitamin",
        "min",
        300,
        20,
        20,
        foods=_omni("Lachs", "Hering") + _veg("Eier") + _v("Pfifferlinge"),
        note="Über Essen kaum zu decken, der größte Teil entsteht durch Sonne auf der Haut.",
    ),
    Nutrient(
        "vit_e",
        "Vitamin E",
        "mg",
        "vitamin",
        "min",
        200,
        14,
        12,
        foods=_v("Mandeln", "Haselnüsse", "Sonnenblumenöl", "Avocado"),
    ),
    Nutrient(
        "vit_k",
        "Vitamin K",
        "µg",
        "vitamin",
        "min",
        2000,
        70,
        60,
        foods=_v("Spinat", "Grünkohl", "Brokkoli", "Feldsalat"),
    ),
    Nutrient(
        "folate",
        "Folat",
        "µg",
        "vitamin",
        "min",
        4000,
        300,
        300,
        foods=_v("Spinat", "Kichererbsen", "Feldsalat", "Spargel", "Orangen"),
    ),
    Nutrient(
        "calcium",
        "Kalzium",
        "mg",
        "mineral",
        "min",
        3000,
        1000,
        1000,
        foods=_veg("Joghurt", "Bergkäse", "Milch") + _v("Grünkohl", "Kalziumreiches Mineralwasser", "Tofu"),
    ),
    Nutrient(
        "iron",
        "Eisen",
        "mg",
        "mineral",
        "min",
        130,
        11,
        16,
        foods=_v("Linsen", "Haferflocken", "Kürbiskerne", "Hirse") + _omni("Rindfleisch"),
        note="Zusammen mit Vitamin C nimmt der Körper pflanzliches Eisen besser auf.",
    ),
    Nutrient(
        "magnesium",
        "Magnesium",
        "mg",
        "mineral",
        "min",
        800,
        350,
        300,
        foods=_v("Kürbiskerne", "Mandeln", "Vollkornbrot", "Bananen", "Haferflocken"),
    ),
    Nutrient(
        "potassium",
        "Kalium",
        "mg",
        "mineral",
        "min",
        8000,
        4000,
        4000,
        foods=_v("Kartoffeln", "Bananen", "Bohnen", "Spinat", "Avocado"),
    ),
    Nutrient(
        "zinc",
        "Zink",
        "mg",
        "mineral",
        "min",
        100,
        14,
        8,
        foods=_v("Haferflocken", "Kürbiskerne", "Linsen") + _veg("Käse") + _omni("Rindfleisch"),
    ),
    Nutrient(
        "iodine",
        "Jod",
        "µg",
        "mineral",
        "min",
        5000,
        150,
        150,
        foods=_omni("Seelachs", "Garnelen") + _veg("Milch") + _v("Jodsalz (sparsam)"),
    ),
)

BY_KEY = {n.key: n for n in NUTRIENTS}
KEYS = tuple(BY_KEY)


class ProfileLike(Protocol):
    sex: str
    birth_year: int
    birth_date: date | None
    height_cm: float
    weight_kg: float
    activity: str
    goal: str
    kcal_target: int | None


def age_on(p: ProfileLike, day: date) -> int:
    if not p.birth_date:
        return day.year - p.birth_year
    before_birthday = (day.month, day.day) < (p.birth_date.month, p.birth_date.day)
    return day.year - p.birth_date.year - before_birthday


def energy_target(p: ProfileLike, day: date) -> int:
    """Mifflin-St Jeor times activity plus the goal; an own target wins. Never below 1200 kcal."""
    if p.kcal_target:
        return p.kcal_target
    age = max(18, age_on(p, day))
    # "x": the mean of the two constants
    constant = {"m": 5, "f": -161}.get(p.sex, -78)
    base = 10 * p.weight_kg + 6.25 * p.height_cm - 5 * age + constant
    kcal = base * ACTIVITY.get(p.activity, ACTIVITY["medium"]) + GOAL_KCAL.get(p.goal, 0)
    return max(1200, int(round(kcal, -1)))


def targets(p: ProfileLike, day: date, burned: int = 0) -> dict[str, float]:
    """Daily target (or limit) per nutrient for this person. Sport raises the energy and what depends on it."""
    kcal = energy_target(p, day) + burned
    result: dict[str, float] = {}
    for n in NUTRIENTS:
        if p.sex == "m":
            result[n.key] = n.male
        elif p.sex == "f":
            result[n.key] = n.female
        else:
            result[n.key] = round((n.male + n.female) / 2, 2)
    result["kcal"] = kcal
    # More protein while losing or gaining weight, 0.8 g per kg otherwise.
    result["protein"] = round(p.weight_kg * (0.8 if p.goal == "keep" else 1.2))
    result["carbs"] = round(kcal * 0.50 / 4)
    result["fat"] = round(kcal * 0.30 / 9)
    result["sugar"] = round(kcal * 0.10 / 4)
    result["sat_fat"] = round(kcal * 0.10 / 9)
    # 0.5 % of the energy as ALA plus 0.25 g EPA/DHA
    result["omega3"] = round(kcal * 0.005 / 9 + 0.25, 1)
    return result


_ALLOWED: dict[str, tuple[str, ...]] = {
    "vegan": ("vegan",),
    "vegetarian": ("vegan", "vegetarian"),
    "omnivore": ("vegan", "vegetarian", "omnivore"),
}


def foods_for(nutrient: Nutrient, diet: str, limit: int = 4) -> list[str]:
    allowed = _ALLOWED.get(diet, _ALLOWED["omnivore"])
    return [f.name for f in nutrient.foods if f.diet in allowed][:limit]


def clean(per_100g: dict[str, object]) -> dict[str, float]:
    """All known keys, numbers only, inside plausible bounds; parts never exceed their whole."""
    out: dict[str, float] = {}
    for n in NUTRIENTS:
        value = per_100g.get(n.key, 0)
        if isinstance(value, bool) or not isinstance(value, int | float) or value != value:
            value = 0
        out[n.key] = round(min(max(float(value), 0.0), n.max_per_100g), 3)
    out["sugar"] = min(out["sugar"], out["carbs"])
    out["sat_fat"] = min(out["sat_fat"], out["fat"])
    out["omega3"] = min(out["omega3"], out["fat"])
    return out


def scale(per_100g: dict[str, float], grams: float) -> dict[str, float]:
    return {k: per_100g.get(k, 0.0) * grams / 100 for k in KEYS}


def add(parts: list[dict[str, float]]) -> dict[str, float]:
    return {k: round(sum(p.get(k, 0.0) for p in parts), 2) for k in KEYS}
