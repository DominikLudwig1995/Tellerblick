from __future__ import annotations

import io
import json
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import nutrients
from app.ai import OpenRouter
from app.config import Settings
from app.main import create_app


def values(**known: float) -> list[float]:
    """As the AI answers: only the numbers, in the order of the nutrients."""
    return [known.get(key, 0.0) for key in nutrients.KEYS]


def per_100g(**values: float) -> dict[str, float]:
    return dict.fromkeys(nutrients.KEYS, 0.0) | values


OATS = {
    "name": "Haferflocken",
    "grams": 60,
    "category": "wholegrain",
    "nova": 1,
    "values": values(
        kcal=370, protein=13, carbs=59, sugar=1, fat=7, sat_fat=1.2, fiber=10, iron=4.4, omega3=0.1
    ),
}
BERRIES = {
    "name": "Blaubeeren",
    "grams": 100,
    "category": "fruit",
    "nova": 1,
    "values": values(kcal=46, protein=0.6, carbs=7, sugar=7, fat=0.6, fiber=5, vit_c=22),
}


def meal_answer(**changes: object) -> dict[str, object]:
    return {
        "is_food": True,
        "title": "Porridge mit Blaubeeren",
        "summary": "Warme Haferflocken mit Beeren.",
        "tip": "Ein paar Nüsse dazu liefern gute Fette.",
        "confidence": 0.9,
        "items": [OATS, BERRIES],
    } | changes


COACH_ANSWER = {
    "intro": "Du bist auf einem guten Weg.",
    "ideas": [
        {"title": "Linsensalat", "why": "Eisen", "ingredients": ["100 g Linsen"], "minutes": 20, "kcal": 420},
    ],
}


class FakeOpenRouter:
    """Stands in for the HTTP side of OpenRouter; `replies` are used up first, then `answer`."""

    def __init__(self) -> None:
        self.answer: object = meal_answer()
        self.replies: list[httpx.Response | Exception] = []
        self.requests: list[dict[str, object]] = []
        # Second question, which entry of the nutrient table it is: 0 for every line keeps the estimates
        self.picks: object = "zero"
        self.choose_reply: httpx.Response | None = None
        self.chosen: list[dict[str, object]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["response_format"]["json_schema"]["name"] == "choose":
            return self.choose(body)
        self.requests.append(body)
        if self.replies:
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        answer = COACH_ANSWER if body["response_format"]["json_schema"]["name"] == "coach" else self.answer
        content = answer if isinstance(answer, str) else json.dumps(answer)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}], "usage": {"cost": 0.002}}
        )

    def choose(self, body: dict[str, object]) -> httpx.Response:
        self.chosen.append(body)
        if self.choose_reply:
            return self.choose_reply
        lines = body["messages"][1]["content"][0]["text"].splitlines()  # type: ignore[index]
        picks = [0] * len(lines) if self.picks == "zero" else self.picks
        cost = 0.0 if self.picks == "zero" else 0.0001
        content = json.dumps({"picks": picks})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}], "usage": {"cost": cost}}
        )

    def client(self, settings: Settings) -> OpenRouter:
        return OpenRouter(settings, httpx.AsyncClient(transport=httpx.MockTransport(self.handler)), pause=0)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="sqlite://", openrouter_api_key="test-key", auth_header="Remote-User", reminders=False
    )


@pytest.fixture
def fake() -> FakeOpenRouter:
    return FakeOpenRouter()


@pytest.fixture
def client(settings: Settings, fake: FakeOpenRouter, tmp_path) -> Iterator[TestClient]:
    app = create_app(settings, fake.client(settings), dist=tmp_path / "none")
    with TestClient(app, headers={"Remote-User": "anna"}) as c:
        yield c


def picture(size: tuple[int, int] = (1600, 1200), fmt: str = "JPEG", **options: object) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(out, format=fmt, **options)
    return out.getvalue()


@pytest.fixture
def add_meal(client: TestClient):
    counter = iter(range(1000))

    def add(photo: bytes | None = None, **form: object) -> dict[str, object]:
        data = {"client_id": f"client-{next(counter):04}", "note": "Porridge"} | form
        response = client.post("/api/meals", data=data, files={"photo": photo} if photo else None)
        assert response.status_code == 201, response.text
        return client.get(f"/api/meals/{response.json()['id']}").json()

    return add
