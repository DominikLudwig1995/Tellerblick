"""Calculations without HTTP: nutrients, score, overviews, pictures, settings, schema."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from PIL import Image
from sqlalchemy import inspect, text

from app import config, images, nutrients, scoring, summary
from app.db import init_db, make_engine
from app.models import Meal, MealItem, Profile
from app.service import guess_meal_type
from tests.conftest import per_100g, picture

BERLIN = ZoneInfo("Europe/Berlin")


@dataclass
class Item:
    grams: float
    category: str = "other"
    nova: int = 1
    per_100g: dict[str, float] = field(default_factory=dict)


# --- targets --------------------------------------------------------------------------------------------------


DAY = date(2026, 6, 1)


def test_age_changes_on_the_birthday() -> None:
    person = Profile(user="a", birth_date=date(1995, 10, 21), birth_year=1950)
    assert nutrients.age_on(person, date(2026, 10, 20)) == 30
    assert nutrients.age_on(person, date(2026, 10, 21)) == 31
    assert nutrients.age_on(Profile(user="a", birth_year=1996), DAY) == 30


def test_energy_follows_mifflin_st_jeor() -> None:
    man = Profile(user="a", sex="m", birth_year=1996, height_cm=180, weight_kg=80, activity="medium")
    # (800 + 1125 - 150 + 5) * 1.6 = 2848
    assert nutrients.energy_target(man, DAY) == 2850
    woman = Profile(user="a", sex="f", birth_year=1996, height_cm=180, weight_kg=80, activity="medium")
    assert nutrients.energy_target(woman, DAY) == 2580


@pytest.mark.parametrize(("goal", "difference"), [("lose", -400), ("keep", 0), ("gain", 300)])
def test_goal_moves_the_energy(goal: str, difference: int) -> None:
    keep = nutrients.energy_target(Profile(user="a"), DAY)
    assert nutrients.energy_target(Profile(user="a", goal=goal), DAY) == keep + difference


def test_own_target_wins_and_there_is_a_floor() -> None:
    assert nutrients.energy_target(Profile(user="a", kcal_target=1900), DAY) == 1900
    tiny = Profile(
        user="a", sex="f", birth_year=1930, height_cm=140, weight_kg=35, activity="low", goal="lose"
    )
    assert nutrients.energy_target(tiny, DAY) == 1200


def test_targets_depend_on_sex() -> None:
    iron = {s: nutrients.targets(Profile(user="a", sex=s), DAY)["iron"] for s in "mfx"}
    assert iron == {"m": 11, "f": 16, "x": 13.5}


def test_every_nutrient_has_a_target() -> None:
    result = nutrients.targets(Profile(user="a"), DAY)
    assert set(result) == set(nutrients.KEYS)
    assert all(v > 0 for v in result.values())


def test_more_protein_when_the_weight_changes() -> None:
    assert nutrients.targets(Profile(user="a", weight_kg=80), DAY)["protein"] == 64
    assert nutrients.targets(Profile(user="a", weight_kg=80, goal="gain"), DAY)["protein"] == 96


def test_clean_removes_nonsense() -> None:
    out = nutrients.clean(
        {"kcal": 5000, "carbs": 10, "sugar": 40, "fat": 5, "sat_fat": 9, "omega3": 7, "iron": -3, "salt": "viel",
         "zinc": True, "vit_c": float("nan"), "unknown": 1}
    )  # fmt: skip
    assert out["kcal"] == 900
    assert out["sugar"] == 10
    assert out["sat_fat"] == out["omega3"] == 5
    assert out["iron"] == out["salt"] == out["zinc"] == out["vit_c"] == 0
    assert set(out) == set(nutrients.KEYS)


@pytest.mark.parametrize("n", [n for n in nutrients.NUTRIENTS if n.kind == "min"], ids=lambda n: n.key)
@pytest.mark.parametrize("diet", ["omnivore", "vegetarian", "vegan"])
def test_everybody_gets_a_food_for_every_gap(n: nutrients.Nutrient, diet: str) -> None:
    names = nutrients.foods_for(n, diet)
    assert names
    allowed = {f.name for f in n.foods if diet == "omnivore" or f.diet == "vegan" or f.diet == diet}
    assert set(names) <= allowed


def test_no_fish_for_vegans() -> None:
    assert "Lachs" in nutrients.foods_for(nutrients.BY_KEY["omega3"], "omnivore", 10)
    assert "Lachs" not in nutrients.foods_for(nutrients.BY_KEY["omega3"], "vegan", 10)


# --- score ----------------------------------------------------------------------------------------------------

SALAD = [
    Item(250, "vegetable", 1, per_100g(kcal=20, protein=1.2, carbs=3, sugar=2.5, fiber=2)),
    Item(120, "meat", 1, per_100g(kcal=110, protein=23, fat=2, sat_fat=0.6, salt=0.6)),
    Item(10, "fat", 2, per_100g(kcal=884, fat=100, sat_fat=14)),
]
BURGER = [
    Item(
        220,
        "other",
        4,
        per_100g(kcal=255, protein=13, carbs=22, sugar=5, fat=13, sat_fat=5, fiber=1.5, salt=1.3),
    ),
    Item(
        150,
        "starch",
        4,
        per_100g(kcal=300, protein=3.5, carbs=38, sugar=0.5, fat=15, sat_fat=1.8, fiber=3.5, salt=1),
    ),
    Item(400, "drink", 4, per_100g(kcal=42, carbs=10.6, sugar=10.6)),
]


def test_salad_beats_burger() -> None:
    good, bad = scoring.score(SALAD), scoring.score(BURGER)
    assert good and bad
    assert good.value >= 80
    assert good.grade == "sehr gesund"
    assert bad.value < 35
    assert bad.grade == "ungesund"
    assert "Stark verarbeitet" in [r["text"] for r in bad.reasons]
    assert "Viel Zucker" in [r["text"] for r in bad.reasons]


def test_reasons_start_with_the_biggest() -> None:
    result = scoring.score(BURGER)
    assert result
    points = [abs(int(r["points"])) for r in result.reasons]
    assert points == sorted(points, reverse=True)


def test_fruit_sugar_is_not_punished() -> None:
    sugar = per_100g(kcal=54, carbs=12, sugar=12, fiber=2)
    apple, sweet = (
        scoring.score([Item(150, "fruit", 1, sugar)]),
        scoring.score([Item(150, "sweet", 1, sugar)]),
    )
    assert apple and sweet
    assert apple.value > sweet.value + 30


def test_order_of_everyday_meals() -> None:
    """Values as the model reports them. Before 2026-12-30 fries and salad with feta were the wrong way round."""
    fries = [
        Item(
            150,
            "starch",
            3,
            per_100g(kcal=290, protein=3.4, carbs=38, fat=14, sat_fat=1.5, fiber=3.8, salt=0.6),
        )
    ]
    croissant = [
        Item(
            60,
            "starch",
            3,
            per_100g(kcal=410, protein=8, carbs=45, sugar=6, fat=21, sat_fat=13, fiber=2, salt=1),
        )
    ]
    greek = [
        Item(200, "vegetable", 1, per_100g(kcal=20, protein=1, carbs=3, sugar=3, fiber=1.5)),
        Item(60, "dairy", 3, per_100g(kcal=265, protein=15, carbs=1, fat=22, sat_fat=15, salt=2.8)),
        Item(8, "fat", 2, per_100g(kcal=884, fat=100, sat_fat=14)),
    ]
    values = [s.value for s in (scoring.score(greek), scoring.score(fries), scoring.score(croissant)) if s]
    assert values == sorted(values, reverse=True)
    assert values[0] >= 60
    assert values[1] < 50
    fried = scoring.score(fries)
    assert fried and "Frittiert oder sehr fettig" in [r["text"] for r in fried.reasons]


def test_little_energy_softens_the_penalties() -> None:
    milk = per_100g(kcal=45, protein=2.5, carbs=3.5, sugar=3.5, fat=2.3, sat_fat=1.5)
    cup, jug = scoring.score([Item(180, "dairy", 1, milk)]), scoring.score([Item(1000, "dairy", 1, milk)])
    assert cup and jug
    assert cup.value > jug.value


def test_water_and_alcohol() -> None:
    water = scoring.score([Item(300, "drink", 1, per_100g())])
    beer = scoring.score([Item(500, "alcohol", 3, per_100g(kcal=43, carbs=3, protein=0.5))])
    spritzer = scoring.score([Item(20, "alcohol", 3, per_100g(kcal=80))])
    assert water and beer and spritzer
    assert water.value == 85
    assert beer.value < 50
    assert spritzer.value == 60


def test_nothing_to_score() -> None:
    assert scoring.score([]) is None
    assert scoring.score([Item(0)]) is None


def test_score_stays_in_range() -> None:
    worst = scoring.score(
        [Item(100, "alcohol", 4, per_100g(kcal=500, carbs=80, sugar=80, sat_fat=40, salt=20))]
    )
    best = scoring.score([Item(300, "legume", 1, per_100g(kcal=100, protein=20, fiber=20))])
    assert worst and worst.value == 0
    assert best and best.value == 100


@pytest.mark.parametrize(
    ("value", "name"),
    [
        (100, "sehr gesund"),
        (80, "sehr gesund"),
        (79, "gesund"),
        (50, "ausgewogen"),
        (35, "eher ungesund"),
        (0, "ungesund"),
    ],
)
def test_grades(value: int, name: str) -> None:
    assert scoring.grade(value) == name


# --- overviews ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("day", "hours"), [("2026-03-29", 23), ("2026-10-25", 25), ("2026-06-01", 24)])
def test_day_length_with_clock_change(day: str, hours: int) -> None:
    start, end = summary.day_bounds(date.fromisoformat(day), BERLIN)
    assert (end - start).total_seconds() == hours * 3600


def test_late_meal_belongs_to_the_local_day() -> None:
    assert summary.local_day(datetime(2026, 6, 1, 22, 30, tzinfo=UTC), BERLIN) == date(2026, 6, 2)


def _meal(meal_id: int, moment: datetime, **values: float) -> tuple[Meal, MealItem]:
    meal = Meal(
        id=meal_id, user="a", client_id=str(meal_id), eaten_at=moment, status="done", title=f"M{meal_id}"
    )
    meal.nutrients = per_100g(**values)
    item = MealItem(meal_id=meal_id, name="x", grams=100, category="vegetable", per_100g=per_100g(**values))
    score = scoring.score([item])
    meal.score = score.value if score else None
    return meal, item


def test_day_shows_gaps_and_limits() -> None:
    meal, item = _meal(1, datetime(2026, 6, 1, 10, tzinfo=UTC), kcal=2300, salt=12, protein=80)
    profile = Profile(user="a", diet="vegan")
    result = summary.day_summary(date(2026, 6, 1), date(2026, 6, 2), [meal], [item], profile)
    gaps = [g["key"] for g in result["advice"]["gaps"]]
    assert "fiber" in gaps
    assert "protein" not in gaps
    assert [x["key"] for x in result["advice"]["limits"]] == ["salt"]
    assert result["running"] is False
    # the food that closes the most gaps comes first
    covers = [len(f["covers"]) for f in result["advice"]["foods"]]
    assert covers == sorted(covers, reverse=True)
    assert covers[0] > 1


def test_empty_day_gives_no_advice() -> None:
    result = summary.day_summary(date(2026, 6, 1), date(2026, 6, 1), [], [], Profile(user="a"))
    assert result["advice"] == {"gaps": [], "limits": [], "foods": []}
    assert result["score"] is None
    assert result["running"] is True


def test_week_averages_finished_days_only() -> None:
    monday = date(2026, 6, 1)
    pairs = [
        _meal(1, datetime(2026, 6, 1, 10, tzinfo=UTC), kcal=2000, fiber=30),
        _meal(2, datetime(2026, 6, 2, 10, tzinfo=UTC), kcal=1000, sugar=50, carbs=50),
        _meal(3, datetime(2026, 6, 3, 6, tzinfo=UTC), kcal=100),  # today, only breakfast so far
    ]
    meals, items = [p[0] for p in pairs], [p[1] for p in pairs]
    result = summary.week_summary(monday, date(2026, 6, 3), meals, items, Profile(user="a"), BERLIN)
    kcal = next(r for r in result["nutrients"] if r["key"] == "kcal")
    assert kcal["amount"] == 1500
    assert result["days_counted"] == 2
    assert [d["meals"] for d in result["days"]] == [1, 1, 1, 0, 0, 0, 0]
    assert result["days"][3]["score"] is None
    assert result["best"]["id"] == 1
    assert result["worst"]["id"] != 1


def test_week_on_the_first_day_uses_today() -> None:
    meal, item = _meal(1, datetime(2026, 6, 3, 10, tzinfo=UTC), kcal=500)
    result = summary.week_summary(
        date(2026, 6, 1), date(2026, 6, 3), [meal], [item], Profile(user="a"), BERLIN
    )
    assert result["days_counted"] == 1
    assert result["worst"] is None


def test_empty_week() -> None:
    result = summary.week_summary(date(2026, 6, 1), date(2026, 6, 3), [], [], Profile(user="a"), BERLIN)
    assert result["days_counted"] == 0
    assert result["advice"]["gaps"] == []
    assert result["best"] is None


@pytest.mark.parametrize(
    ("hour", "kind"), [(8, "breakfast"), (12, "lunch"), (16, "snack"), (19, "dinner"), (1, "snack")]
)
def test_meal_type_from_the_time(hour: int, kind: str) -> None:
    assert guess_meal_type(datetime(2026, 6, 1, hour, tzinfo=BERLIN), BERLIN) == kind


# --- pictures -------------------------------------------------------------------------------------------------


def test_picture_is_shrunk_and_loses_its_metadata() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotated by 90 degrees
    exif[0x010F] = "PhoneMaker"
    full, thumb = images.prepare(picture((4000, 3000), exif=exif))
    with Image.open(io.BytesIO(full)) as img:
        assert img.size == (960, 1280)  # upright now
        assert not img.getexif()
    with Image.open(io.BytesIO(thumb)) as img:
        assert img.size == (360, 360)
    assert b"PhoneMaker" not in full


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_other_formats(fmt: str) -> None:
    assert images.prepare(picture((50, 40), fmt))[0][:2] == b"\xff\xd8"


@pytest.mark.parametrize("data", [b"", b"not a picture", picture()[:300], picture((20, 20), "GIF")])
def test_broken_pictures(data: bytes) -> None:
    with pytest.raises(images.ImageError):
        images.prepare(data)


def test_too_many_pixels(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 700)
    with pytest.raises(images.ImageError, match="zu groß"):
        images.prepare(picture((30, 30)))


# --- settings and schema -------------------------------------------------------------------------------------


def test_settings_from_the_environment() -> None:
    s = config.load(
        {
            "OPENROUTER_API_KEY": " k ",
            "MAX_ANALYSES_PER_DAY": "7",
            "OPENROUTER_DATA_COLLECTION": "true",
            "TIMEZONE": "",
        }
    )
    assert (s.openrouter_api_key, s.max_analyses_per_day, s.openrouter_data_collection) == ("k", 7, True)
    assert s.tz.key == "Europe/Berlin"


def test_settings_default_to_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_MODEL", "some/model")
    assert config.load().openrouter_model == "some/model"


def test_new_columns_are_added_to_an_old_database(tmp_path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path}/sub/a.db")
    init_db(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE meal DROP COLUMN tip"))
    init_db(engine)
    assert "tip" in {c["name"] for c in inspect(engine).get_columns("meal")}


def test_postgres_engine_has_a_pool() -> None:
    engine = make_engine("postgresql+psycopg://u:p@localhost/x")
    assert engine.dialect.name == "postgresql"
    assert engine.pool.size() == 5  # type: ignore[attr-defined]
