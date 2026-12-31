"""Official nutrient values for what the model recognized.

The table is the German nutrient database BLS 4.0 (Max Rubner-Institut, CC BY 4.0), built by scripts/foods.py. The model
names the food and guesses its values; this module finds entries that fit both. The guess keeps dry rice away from
cooked rice. Which of the entries it is decides the model again (OpenRouter.choose), names alone are too ambiguous.
"""

from __future__ import annotations

import csv
import gzip
import io
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path

from app import nutrients

PATH = Path(__file__).resolve().parent / "foods.csv.gz"
SOURCE = "Max Rubner-Institut (2025): Bundeslebensmittelschlüssel (BLS), Version 4.0, CC BY 4.0"

CANDIDATES = 8
MAX_DISTANCE = 0.45
# Seasoning belongs to the dish and not to the food: the table lists most foods unsalted.
KEEP_HIGHER = ("salt",)

# The table writes "Hafer Flocken" and "Reis Mehl", people write one word
_SPLIT_NAME = re.compile(r"^(\w+) (Flocken|Mehl|Grieß|Stärke|Schrot|Grütze|Kleie)\b")
_WORD = re.compile(r"[^\W\d_]+")
_ENDINGS = ("en", "er", "es", "n", "e", "s")
# Words that say nothing about what it is
_NOISE = frozenset(
    [
        "mit",
        "ohne",
        "und",
        "oder",
        "aus",
        "in",
        "im",
        "als",
        "am",
        "der",
        "die",
        "das",
        "vermutlich",
        "etwas",
        "leicht",
        "ca",
        "mind",
        "bis",
        "fett",
        "tr",
    ]
)
# How it was prepared: helps to choose, but never makes a match on its own
_STATE = frozenset(
    (
        "roh",
        "gekocht",
        "gegart",
        "gebraten",
        "gebacken",
        "frisch",
        "natur",
        "hell",
        "dunkel",
        "rot",
        "gelb",
        "weiß",
        "gedünstet",
        "frittiert",
        "getrocknet",
        "ungesüßt",
        "gesüßt",
        "rote",
        "roter",
        "rotes",
        "grün",
        "schwarz",
        "geschnitten",
        "gehackt",
        "gewürfelt",
    )
)


@dataclass(frozen=True)
class Food:
    code: str
    name: str
    per_100g: dict[str, float]  # a missing key means: not known


def _stem(word: str) -> str:
    for end in _ENDINGS:
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[: -len(end)]
    return word


# Everyday word (stem) to the word of the table
_SYNONYMS = {
    "milch": "vollmilch",
    "ei": "hühnerei",
    "eier": "hühnerei",
    "hafermilch": "haferdrink",
    "sojamilch": "sojadrink",
    "mandelmilch": "mandeldrink",
    "nudel": "teigwar",
    "pasta": "teigwar",
    "spaghetti": "teigwar",
    "penne": "teigwar",
    "soß": "sauc",
    "öl": "rapsöl",
    "pflanzenöl": "rapsöl",
    "speiseöl": "rapsöl",
    "zwiebel": "speisezwiebel",
    "paprika": "gemüsepaprika",
    "traub": "weintraub",
    "kartoffelbrei": "kartoffelpüree",
}


def words(text: str) -> tuple[str, ...]:
    stems = (_stem(w) for w in _WORD.findall(text.lower()) if w not in _NOISE)
    return tuple(dict.fromkeys(_SYNONYMS.get(s, s) for s in stems))


_STATES = frozenset(_stem(w) for w in _STATE)


def distance(a: dict[str, float], b: dict[str, float]) -> float:
    """How differently two foods feed you: 0 the same, 1 nothing in common. In energy, so fat counts most."""
    parts = (("kcal", 1), ("protein", 4), ("carbs", 4), ("fat", 9))
    difference = sum(abs(a.get(k, 0) - b.get(k, 0)) * factor for k, factor in parts)
    # At least 40 kcal: between two vegetables with 15 and 25 kcal there is no real difference.
    return difference / (2 * max(a.get("kcal", 0), b.get("kcal", 0), 40))


def _alike(a: str, b: str) -> float:
    """1 for the same word, less when one is part of the other: "linse" in "linsensuppe"."""
    if a == b:
        return 1.0
    short, long = sorted((a, b), key=len)
    if len(short) < 4 or short not in long:
        return 0.0
    # The end of a German compound says what it is (Roggenbrot is bread), the beginning only what is in it.
    return (0.85 if long.endswith(short) else 0.5) * (0.5 + 0.5 * len(short) / len(long))


class Table:
    def __init__(self, foods: list[Food]) -> None:
        self.foods = foods
        self.by_code = {f.code: f for f in foods}

    @cached_property
    def _index(self) -> tuple[list[tuple[str, ...]], dict[str, list[int]]]:
        of_foods = [words(_SPLIT_NAME.sub(r"\1\2", f.name)) for f in self.foods]
        where: dict[str, list[int]] = defaultdict(list)
        for i, of_food in enumerate(of_foods):
            for w in of_food:
                where[w].append(i)
        return of_foods, where

    def _weight(self, word: str) -> float:
        if word in _STATES:
            return 0.5
        return math.log(2 + len(self.foods) / (1 + len(self._index[1].get(word, ()))))

    def ranked(self, name: str) -> list[tuple[float, Food]]:
        """All foods that share a word with the name, the most similar first."""
        of_foods, where = self._index
        wanted = words(name)
        # The first real word names the food, the rest describes it
        head = next((w for w in wanted if w not in _STATES), None)
        hits: dict[int, dict[str, tuple[float, str]]] = defaultdict(dict)
        for w in wanted:
            for known, ids in where.items():
                like = _alike(w, known)
                if not like:
                    continue
                value = like * self._weight(w) * (1.5 if w == head else 1)
                for i in ids:
                    if value > hits[i].get(w, (0, ""))[0]:
                        hits[i][w] = value, known
        top = sum(self._weight(w) * (1.5 if w == head else 1) for w in wanted) or 1
        result = []
        for i, found in hits.items():
            if all(w in _STATES for w in found):
                continue
            used = {known for _, known in found.values()}
            extra = sum(1 if w not in _STATES else 0.3 for w in of_foods[i] if w not in used)
            first = 0.12 if of_foods[i][0] in used else 0
            result.append((sum(v for v, _ in found.values()) / top + first - 0.05 * extra, self.foods[i]))
        result.sort(key=lambda r: (-r[0], len(r[1].name), r[1].code))
        return result

    def candidates(self, name: str, guess: dict[str, float], limit: int = CANDIDATES) -> list[Food]:
        """Similar name and similar values. The guess keeps dry rice away from cooked rice."""
        rated = []
        for text, food in self.ranked(name)[:150]:
            apart = distance(guess, food.per_100g)
            if apart <= MAX_DISTANCE:
                rated.append((text - 0.6 * apart, food))
        rated.sort(key=lambda r: -r[0])
        return [food for _, food in rated[:limit]]

    def search(self, text: str, limit: int = 12) -> list[Food]:
        """For the search field: also finds the beginning of a word."""
        return [food for _, food in self.ranked(text)[:limit]]


@lru_cache(maxsize=1)
def table() -> Table:
    foods = []
    with gzip.open(PATH, "rt", encoding="utf-8", newline="") as file:
        for row in csv.DictReader(io.StringIO(file.read())):
            values = {k: float(row[k]) for k in nutrients.KEYS if row[k]}
            foods.append(Food(row["code"], row["name"], values))
    return Table(foods)


def merge(guess: dict[str, float], food: Food) -> dict[str, float]:
    """Official values win, the guess fills what the table does not know."""
    merged = guess | food.per_100g
    for key in KEEP_HIGHER:
        merged[key] = max(guess.get(key, 0), merged.get(key, 0))
    return nutrients.clean(dict(merged))


# First letter of the code: the group of the food, where it says enough for the health score
_GROUPS = {
    "F": "fruit", "G": "vegetable", "M": "dairy", "N": "drink", "P": "alcohol", "Q": "fat", "S": "sweet",
    "T": "fish", "U": "meat", "V": "meat", "W": "meat",
}  # fmt: skip


def category(food: Food, before: str) -> str:
    return _GROUPS.get(food.code[:1], before)
