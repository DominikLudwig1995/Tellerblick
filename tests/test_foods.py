"""Official nutrient values and what the app learns from corrections."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai, foods, nutrients
from app.config import Settings
from tests.conftest import OATS, FakeOpenRouter, meal_answer, per_100g, picture, values

RICE = OATS | {"name": "Reis, gekocht", "grams": 200, "values": values(kcal=130, carbs=28, protein=2.7)}


def code(name: str) -> str:
    return next(f.code for f in foods.table().foods if f.name == name)


def test_the_table_is_complete_and_plausible() -> None:
    table = foods.table()
    assert len(table.foods) == len(table.by_code) > 7000
    oats = table.by_code[code("Hafer Flocken")].per_100g
    assert 330 < oats["kcal"] < 390
    assert 3 < oats["iron"] < 7
    # the source lists B6 in micrograms, we use milligrams
    assert max(f.per_100g.get("vit_b6", 0) for f in table.foods) < 20
    for food in table.foods:
        assert set(food.per_100g) <= set(nutrients.KEYS)


@pytest.mark.parametrize(
    ("name", "guess", "expected"),
    [
        ("Haferflocken", {"kcal": 370, "protein": 13, "carbs": 59, "fat": 7}, "Hafer Flocken"),
        ("Reis, gekocht", {"kcal": 130, "protein": 2.7, "carbs": 28}, "Reis poliert, gekocht"),
        ("Nudeln, gekocht", {"kcal": 150, "protein": 5, "carbs": 30, "fat": 1}, "Teigwaren eifrei, gekocht"),
        ("Milch", {"kcal": 64, "protein": 3.3, "carbs": 4.8, "fat": 3.5}, "Vollmilch frisch"),
        ("Rote Zwiebel", {"kcal": 40, "protein": 1, "carbs": 8}, "Speisezwiebel roh"),
        ("Tomaten", {"kcal": 18, "protein": 1, "carbs": 3}, "Tomate roh"),
    ],
)
def test_candidates(name: str, guess: dict[str, float], expected: str) -> None:
    found = foods.table().candidates(name, per_100g(**guess))
    assert len(found) <= foods.CANDIDATES
    assert any(f.name.startswith(expected) for f in found), [f.name for f in found]


def test_dry_rice_is_no_candidate_for_cooked_rice() -> None:
    found = foods.table().candidates("Reis", per_100g(kcal=130, protein=2.7, carbs=28))
    assert found
    assert all(f.per_100g["kcal"] < 250 for f in found)


def test_nothing_similar() -> None:
    assert foods.table().candidates("Xyzzy", per_100g(kcal=100)) == []
    assert foods.table().candidates("gekocht", per_100g(kcal=100)) == []
    assert foods.table().ranked("") == []


def test_unknown_values_keep_the_estimate_and_salt_is_not_lost() -> None:
    food = foods.Food("X1", "Test", {"kcal": 100, "carbs": 20, "salt": 0.01})
    merged = foods.merge(per_100g(kcal=90, salt=1.2, iodine=5), food)
    assert (merged["kcal"], merged["iodine"], merged["salt"]) == (100, 5, 1.2)


async def test_the_picked_entry_replaces_the_estimate(fake: FakeOpenRouter, settings: Settings) -> None:
    fake.answer = meal_answer(items=[RICE])
    fake.picks = [1]
    result, cost = await fake.client(settings).analyze(None, "Reis")
    item = result.items[0]
    assert item.food_code
    assert item.name == "Reis, gekocht"
    assert item.per_100g["kcal"] == foods.table().by_code[item.food_code].per_100g["kcal"]
    assert cost == pytest.approx(0.0021)
    assert "Reis, gekocht [130]: 1 " in fake.chosen[0]["messages"][1]["content"][0]["text"]


@pytest.mark.parametrize("picks", [[0], [99], ["1"], [1, 1], "1", None])
async def test_strange_picks_keep_the_estimate(
    fake: FakeOpenRouter, settings: Settings, picks: object
) -> None:
    fake.answer = meal_answer(items=[RICE])
    fake.picks = picks
    result, _ = await fake.client(settings).analyze(None, "Reis")
    assert result.items[0].food_code == ""
    assert result.items[0].per_100g["kcal"] == 130


async def test_a_meal_survives_when_the_second_question_fails(
    fake: FakeOpenRouter, settings: Settings
) -> None:
    fake.choose_reply = httpx.Response(400)
    result, cost = await fake.client(settings).analyze(None, "Porridge")
    assert len(result.items) == 2
    assert cost == 0.002


async def test_nothing_to_choose_is_not_asked(fake: FakeOpenRouter, settings: Settings) -> None:
    fake.answer = meal_answer(items=[OATS | {"name": "Xyzzy"}])
    await fake.client(settings).analyze(None, "?")
    assert fake.chosen == []


async def test_habits_are_part_of_the_question(fake: FakeOpenRouter, settings: Settings) -> None:
    fake.picks = [0]
    fake.answer = meal_answer(items=[OATS, OATS | {"name": "Blaubeeren"}])
    known = ai.Habits(
        [{"name": "Haferflocken", "grams": 80}], {foods.words("Blaubeeren"): code("Heidelbeere roh")}
    )
    result, _ = await fake.client(settings).analyze(None, "Porridge", habits=known)
    assert "Haferflocken 80 g" in fake.requests[0]["messages"][1]["content"][0]["text"]
    berries = result.items[1]
    assert (berries.name, berries.recognized, berries.category) == ("Heidelbeere roh", "Blaubeeren", "fruit")


# --- API ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("Haferflocken", "Hafer Flocken"),
        ("reismehl", "Reis Mehl"),
        ("Himbeere", "Himbeere roh"),
        ("Tofu", "Tofu"),
    ],
)
def test_the_plain_food_comes_first(text: str, first: str) -> None:
    assert foods.table().search(text)[0].name == first


def test_search(client: TestClient) -> None:
    found = client.get("/api/foods", params={"q": "Hafermilch"}).json()
    assert len(found) <= 12
    assert {"code", "name", "kcal"} == set(client.get("/api/foods", params={"q": "tofu"}).json()[0])
    assert client.get("/api/foods", params={"q": "t"}).status_code == 422


def test_pick_another_food_and_the_app_remembers(client: TestClient, fake: FakeOpenRouter, add_meal) -> None:
    meal = add_meal()
    item = meal["items"][1]
    assert item["source"] is None
    url = f"/api/meals/{meal['id']}/items/{item['id']}"
    assert client.patch(url, json={"food_code": "nope"}).status_code == 422
    changed = client.patch(url, json={"food_code": code("Himbeere roh")}).json()
    assert changed["items"][1]["name"] == changed["items"][1]["source"] == "Himbeere roh"
    assert changed["nutrients"]["kcal"] != meal["nutrients"]["kcal"]
    # picking again keeps the name the model used
    client.patch(url, json={"food_code": code("Heidelbeere roh")})
    assert add_meal()["items"][1]["name"] == "Heidelbeere roh"
    # another person is not affected
    other = {"Remote-User": "bob"}
    created = client.post("/api/meals", data={"client_id": "bobs-meal", "note": "x"}, headers=other).json()
    assert client.get(f"/api/meals/{created['id']}", headers=other).json()["items"][1]["name"] == "Blaubeeren"


def test_portions_are_learned(client: TestClient, fake: FakeOpenRouter, add_meal) -> None:
    assert client.get("/api/habits").json() == {"portions": [], "dishes": []}
    for grams in (80, 90, 85):
        meal = add_meal(picture())
        client.patch(f"/api/meals/{meal['id']}/items/{meal['items'][0]['id']}", json={"grams": grams})
    learned = client.get("/api/habits").json()
    assert learned["portions"] == [{"name": "Haferflocken", "grams": 85, "count": 3}]
    [dish] = learned["dishes"]
    assert (dish["title"], dish["count"], dish["grams"], dish["has_photo"]) == (
        "Porridge mit Blaubeeren", 3, 185, True,
    )  # fmt: skip
    add_meal()
    assert "Haferflocken 85 g" in fake.requests[-1]["messages"][1]["content"][0]["text"]
    assert client.get("/api/habits", headers={"Remote-User": "bob"}).json()["portions"] == []


def test_rename_is_no_correction_of_the_amount(client: TestClient, add_meal) -> None:
    meal = add_meal()
    client.patch(f"/api/meals/{meal['id']}/items/{meal['items'][0]['id']}", json={"name": "Hirse"})
    assert client.get("/api/habits").json()["portions"] == []
