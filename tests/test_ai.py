"""The OpenRouter client: request, retries, and answers that cannot be trusted."""

from __future__ import annotations

import json

import httpx
import pytest

from app import ai
from app.config import Settings
from tests.conftest import COACH_ANSWER, OATS, FakeOpenRouter, meal_answer


async def test_request_contains_picture_note_and_privacy(fake: FakeOpenRouter, settings: Settings) -> None:
    result, cost = await fake.client(settings).analyze(b"jpeg", "mit Hafermilch")
    assert result.title == "Porridge mit Blaubeeren"
    assert [i.name for i in result.items] == ["Haferflocken", "Blaubeeren"]
    assert cost == 0.002
    body = fake.requests[0]
    assert body["model"] == settings.openrouter_model
    assert body["provider"] == {"data_collection": "deny"}
    content = body["messages"][1]["content"]
    assert "mit Hafermilch" in content[0]["text"]
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_a_weighed_meal_goes_to_the_other_model(fake: FakeOpenRouter, settings: Settings) -> None:
    await fake.client(settings).analyze(b"jpeg", "Insgesamt gewogen: 320 g")
    assert fake.requests[0]["model"] == settings.openrouter_model_weighed != settings.openrouter_model


async def test_a_shifted_row_of_numbers_is_asked_again(fake: FakeOpenRouter, settings: Settings) -> None:
    short = meal_answer(items=[OATS | {"values": [370, 13]}])
    reply = {"choices": [{"message": {"content": json.dumps(short)}}], "usage": {"cost": 0.001}}
    fake.replies = [httpx.Response(200, json=reply)]
    result, cost = await fake.client(settings).analyze(None, "Porridge")
    assert result.items[0].per_100g["kcal"] == 370
    assert cost == pytest.approx(0.003)
    assert len(fake.requests) == 2


async def test_text_only_and_data_collection_allowed(fake: FakeOpenRouter) -> None:
    s = Settings(openrouter_api_key="k", openrouter_data_collection=True)
    await fake.client(s).analyze(None, "Apfel")
    assert len(fake.requests[0]["messages"][1]["content"]) == 1
    assert fake.requests[0]["provider"] == {"data_collection": "allow"}


async def test_retries_then_succeeds(fake: FakeOpenRouter, settings: Settings) -> None:
    fake.replies = [httpx.ConnectError("down"), httpx.Response(503)]
    result, _ = await fake.client(settings).analyze(None, "Apfel")
    assert result.items
    assert len(fake.requests) == 3


@pytest.mark.parametrize(
    ("replies", "message"),
    [
        ([httpx.ConnectError("x")] * 3, "nicht erreichbar"),
        ([httpx.Response(429)] * 3, "HTTP 429"),
        ([httpx.Response(401)], "Schlüssel"),
        ([httpx.Response(402)], "Guthaben"),
        ([httpx.Response(400)], "HTTP 400"),
        ([httpx.Response(200, json={"error": {"message": "x"}})], "keine Antwort"),
        ([httpx.Response(200, text="<html>")], "keine Antwort"),
        ([httpx.Response(200, json={"choices": [{"message": {"content": None}}]})], "unverständlich"),
    ],
)
async def test_errors_are_explained(
    fake: FakeOpenRouter, settings: Settings, replies: list[httpx.Response | Exception], message: str
) -> None:
    fake.replies = replies
    with pytest.raises(ai.AiError, match=message):
        await fake.client(settings).analyze(None, "Apfel")


async def test_without_a_key_nothing_is_sent(fake: FakeOpenRouter) -> None:
    with pytest.raises(ai.AiError, match="OPENROUTER_API_KEY"):
        await fake.client(Settings()).analyze(None, "Apfel")
    assert fake.requests == []


async def test_coach(fake: FakeOpenRouter, settings: Settings) -> None:
    client = fake.client(settings)
    result, _ = await client.coach({"heute_gegessen": []})
    assert result.ideas[0]["title"] == "Linsensalat"
    await client.close()


def test_default_client() -> None:
    assert ai.OpenRouter(Settings()).client.timeout.connect == 10


@pytest.mark.parametrize(
    "text",
    ['{"a": 1}', '```json\n{"a": 1}\n```', 'Gerne! {"a": 1} Guten Appetit'],
    ids=["plain", "fence", "chatty"],
)
def test_json_in_any_wrapping(text: str) -> None:
    assert ai.parse_json(text) == {"a": 1}


@pytest.mark.parametrize("text", ["", "kein JSON", "{kaputt}", "[1]"])
def test_no_json(text: str) -> None:
    with pytest.raises(ai.AiError):
        ai.parse_json(text)


def test_unusable_items_are_dropped_and_values_bounded() -> None:
    items = [
        "text",
        OATS | {"name": ""},
        OATS | {"grams": 0},
        OATS | {"grams": "viel"},
        OATS | {"values": None},
        OATS | {"grams": 99999, "category": "poison", "nova": 9, "name": "  Brot \n mit  Käse "},
    ]
    result = ai.read_analysis(meal_answer(items=items, confidence=7, title=""))
    assert len(result.items) == 1
    item = result.items[0]
    assert (item.name, item.grams, item.category, item.nova) == ("Brot mit Käse", 3000, "other", 4)
    assert result.title == "Brot mit Käse"
    assert result.confidence == 1


@pytest.mark.parametrize(
    "answer", [meal_answer(is_food=False), meal_answer(items=[]), meal_answer(items="x"), {}]
)
def test_no_food(answer: dict[str, object]) -> None:
    with pytest.raises(ai.AiError, match="kein Essen"):
        ai.read_analysis(answer)


def test_number_of_items_is_limited() -> None:
    assert len(ai.read_analysis(meal_answer(items=[OATS] * 80)).items) == ai.MAX_ITEMS


def test_broken_coach_answers() -> None:
    idea = COACH_ANSWER["ideas"][0]
    result = ai.read_coach({"ideas": ["x", {"title": ""}, idea | {"ingredients": "Linsen", "kcal": None}]})
    assert result.ideas == [
        {"title": "Linsensalat", "why": "Eisen", "ingredients": [], "minutes": 20, "kcal": 0}
    ]
    for bad in ({}, {"ideas": []}, {"ideas": "x"}):
        with pytest.raises(ai.AiError):
            ai.read_coach(bad)


def test_schema_is_strict_everywhere() -> None:
    """Structured output needs every property required and no others allowed."""

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)

    walk(ai.MEAL_SCHEMA)
    walk(ai.COACH_SCHEMA)
    json.dumps(ai.MEAL_SCHEMA)
