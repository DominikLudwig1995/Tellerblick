"""The HTTP API from upload to export."""

from __future__ import annotations

import csv
import io
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import service
from app.config import Settings
from app.main import create_app
from app.models import AiCall, Meal, MealItem, Photo
from tests.conftest import FakeOpenRouter, meal_answer, picture

BOB = {"Remote-User": "bob"}


def days_ago(days: int, hour: int = 12) -> str:
    moment = datetime.now(UTC).replace(hour=hour, minute=0, second=0, microsecond=0) - timedelta(days=days)
    return moment.isoformat()


# --- upload and analysis --------------------------------------------------------------------------------------


def test_photo_to_values(client: TestClient, add_meal) -> None:
    meal = add_meal(picture(), note="")
    assert meal["status"] == "done"
    assert meal["title"] == "Porridge mit Blaubeeren"
    assert meal["nutrients"]["kcal"] == pytest.approx(268)  # 60 g * 3.7 + 100 g * 0.46
    assert meal["score"] >= 80
    assert meal["grade"] == "sehr gesund"
    assert meal["reasons"]
    assert [i["kcal"] for i in meal["items"]] == [222, 46]
    assert "user" not in meal
    for size in ("thumb", "full"):
        photo = client.get(f"/api/meals/{meal['id']}/photo", params={"size": size})
        assert photo.headers["content-type"] == "image/jpeg"
        assert "immutable" in photo.headers["cache-control"]


def test_upload_is_answered_before_the_analysis(client: TestClient) -> None:
    response = client.post("/api/meals", data={"client_id": "abcdefgh", "note": "Apfel"})
    assert response.json()["status"] == "pending"


def test_same_upload_twice_stays_one_meal(client: TestClient, fake: FakeOpenRouter) -> None:
    data = {"client_id": "abcdefgh", "note": "Apfel"}
    first, second = client.post("/api/meals", data=data), client.post("/api/meals", data=data)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert len(fake.requests) == 1


def test_same_upload_at_the_same_moment(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def clash(*_: object, **__: object) -> None:
        raise IntegrityError("insert", {}, Exception("unique"))

    monkeypatch.setattr(Session, "commit", clash)
    response = client.post(
        "/api/meals", data={"client_id": "abcdefgh", "note": "Apfel", "meal_type": "snack"}
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    ("data", "photo", "status"),
    [
        ({"note": " "}, None, 422),
        ({"note": "x"}, b"no picture", 422),
        ({"note": "x"}, b"0" * (1024 * 1024 + 1), 413),
        ({"note": "x", "meal_type": "brunch"}, None, 422),
        ({"note": "x", "client_id": "short"}, None, 422),
        ({"note": "x" * 1001}, None, 422),
    ],
)
def test_bad_uploads(
    fake: FakeOpenRouter, tmp_path, data: dict[str, str], photo: bytes | None, status: int
) -> None:
    s = Settings(database_url="sqlite://", openrouter_api_key="k", max_upload_mb=1)
    with TestClient(create_app(s, fake.client(s), dist=tmp_path / "none")) as client:
        files = {"photo": photo} if photo else None
        response = client.post("/api/meals", data={"client_id": "abcdefgh"} | data, files=files)
        assert response.status_code == status
        assert client.get("/api/meals").json()["total"] == 0


def test_time_of_the_meal(add_meal) -> None:
    assert add_meal(eaten_at="2026-06-01T08:00:00+02:00")["eaten_at"] == "2026-06-01T06:00:00Z"
    without_zone = add_meal(eaten_at="2026-06-01T12:30:00")
    assert without_zone["eaten_at"] == "2026-06-01T10:30:00Z"
    assert without_zone["meal_type"] == "lunch"
    future = datetime.fromisoformat(add_meal(eaten_at="2099-01-01T00:00:00Z")["eaten_at"])
    assert future <= datetime.now(UTC)


def test_failed_analysis_keeps_the_photo_and_can_be_repeated(
    client: TestClient, fake: FakeOpenRouter, add_meal
) -> None:
    fake.answer = meal_answer(is_food=False)
    meal = add_meal(picture())
    assert meal["status"] == "failed"
    assert "kein Essen" in meal["error"]
    assert meal["has_photo"]
    fake.answer = meal_answer()
    again = client.post(f"/api/meals/{meal['id']}/analyze", json={"note": "Porridge mit Hafermilch"})
    assert again.status_code == 202
    fixed = client.get(f"/api/meals/{meal['id']}").json()
    assert (fixed["status"], fixed["error"], fixed["note"]) == ("done", "", "Porridge mit Hafermilch")
    # a second analysis replaces the items
    client.post(f"/api/meals/{meal['id']}/analyze", json={})
    assert len(client.get(f"/api/meals/{meal['id']}").json()["items"]) == 2


def test_unexpected_error_does_not_leave_the_meal_hanging(client: TestClient, monkeypatch, add_meal) -> None:
    async def broken(*_: object) -> None:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(client.app.state.ai, "analyze", broken)
    meal = add_meal()
    assert meal["status"] == "failed"
    assert "secret" not in meal["error"]


def test_interrupted_analysis_is_offered_again(client: TestClient, add_meal) -> None:
    meal = add_meal()
    engine = client.app.state.engine

    def pending_since(minutes: int) -> None:
        with Session(engine) as session:
            row = session.get(Meal, meal["id"])
            row.status, row.status_at = "pending", datetime.now(UTC) - timedelta(minutes=minutes)
            session.add(row)
            session.commit()

    pending_since(1)
    assert client.post(f"/api/meals/{meal['id']}/analyze", json={}).status_code == 409
    assert client.post(f"/api/meals/{meal['id']}/repeat").status_code == 409
    pending_since(10)
    assert client.get(f"/api/meals/{meal['id']}").json()["status"] == "failed"
    assert client.post(f"/api/meals/{meal['id']}/analyze", json={}).status_code == 202


async def test_meal_deleted_during_the_analysis(client: TestClient, settings: Settings, add_meal) -> None:
    meal = add_meal()
    engine, real = client.app.state.engine, client.app.state.ai

    class Slow:
        def __init__(self, fail: bool) -> None:
            self.fail = fail

        async def analyze(self, photo: bytes | None, note: str, *about: str) -> object:
            client.delete(f"/api/meals/{meal['id']}")
            if self.fail:
                raise RuntimeError
            return await real.analyze(photo, note, *about)

    await service.analyze_meal(engine, settings, Slow(False), meal["id"])
    with Session(engine) as session:
        assert session.exec(select(MealItem)).all() == []
        assert [c.ok for c in session.exec(select(AiCall))] == [True, True]
    await service.analyze_meal(engine, settings, Slow(False), 999)
    meal = add_meal()
    await service.analyze_meal(engine, settings, Slow(True), meal["id"])
    assert client.get("/api/meals").json()["total"] == 0


def test_daily_limit(fake: FakeOpenRouter, tmp_path) -> None:
    s = Settings(database_url="sqlite://", openrouter_api_key="k", max_analyses_per_day=1)
    with TestClient(create_app(s, fake.client(s), dist=tmp_path / "none")) as client:
        for n in range(2):
            client.post("/api/meals", data={"client_id": f"abcdefgh{n}", "note": "Apfel"})
        second, first = client.get("/api/meals").json()["meals"]
        assert first["status"] == "done"
        assert second["status"] == "failed"
        assert "Tageslimit" in second["error"]
        assert client.post("/api/coach").status_code == 429
        assert len(fake.requests) == 1


# --- editing --------------------------------------------------------------------------------------------------


def test_correcting_the_amount_scales_everything(client: TestClient, add_meal) -> None:
    meal = add_meal()
    oats = meal["items"][0]
    url = f"/api/meals/{meal['id']}/items/{oats['id']}"
    changed = client.patch(url, json={"grams": 120, "name": "Dinkelflocken"}).json()
    assert changed["items"][0]["name"] == "Dinkelflocken"
    assert changed["nutrients"]["kcal"] == pytest.approx(490)
    assert changed["nutrients"]["iron"] == pytest.approx(5.28)
    without = client.delete(url).json()
    assert without["nutrients"]["kcal"] == pytest.approx(46)
    last = client.delete(f"/api/meals/{meal['id']}/items/{meal['items'][1]['id']}").json()
    assert last["score"] is None
    assert last["grade"] is None
    assert client.delete(url).status_code == 404
    assert client.patch(f"/api/meals/{meal['id']}/items/9999", json={"grams": 5}).status_code == 404


@pytest.mark.parametrize("grams", [0, -5, 5000])
def test_impossible_amounts(client: TestClient, add_meal, grams: float) -> None:
    meal = add_meal()
    url = f"/api/meals/{meal['id']}/items/{meal['items'][0]['id']}"
    assert client.patch(url, json={"grams": grams}).status_code == 422


def test_edit_meal(client: TestClient, add_meal) -> None:
    meal = add_meal()
    body = {
        "title": "Oma Porridge",
        "favorite": True,
        "meal_type": "dinner",
        "eaten_at": "2026-06-01T19:00:00",
    }
    changed = client.patch(f"/api/meals/{meal['id']}", json=body).json()
    assert changed["title"] == "Oma Porridge"
    assert changed["favorite"] is True
    assert changed["eaten_at"] == "2026-06-01T17:00:00Z"
    aware = client.patch(f"/api/meals/{meal['id']}", json={"eaten_at": "2026-06-01T19:00:00Z"}).json()
    assert aware["eaten_at"] == "2026-06-01T19:00:00Z"


def test_delete_takes_everything_along(client: TestClient, add_meal) -> None:
    meal = add_meal(picture())
    assert client.delete(f"/api/meals/{meal['id']}").status_code == 204
    with Session(client.app.state.engine) as session:
        assert session.exec(select(Photo)).all() == []
        assert session.exec(select(MealItem)).all() == []


def test_eaten_again_costs_nothing(client: TestClient, fake: FakeOpenRouter, add_meal) -> None:
    for photo in (picture(), None):
        old = add_meal(photo, eaten_at=days_ago(3))
        calls = len(fake.requests)
        new = client.post(f"/api/meals/{old['id']}/repeat").json()
        assert new["id"] != old["id"]
        assert new["nutrients"] == old["nutrients"]
        assert new["score"] == old["score"]
        assert len(client.get(f"/api/meals/{new['id']}").json()["items"]) == 2
        assert client.get(f"/api/meals/{new['id']}/photo").status_code == (200 if photo else 404)
        assert len(fake.requests) == calls


# --- privacy between users ------------------------------------------------------------------------------------


def test_other_people_see_nothing(client: TestClient, add_meal) -> None:
    meal = add_meal(picture())
    base = f"/api/meals/{meal['id']}"
    item = f"{base}/items/{meal['items'][0]['id']}"
    assert client.get("/api/meals", headers=BOB).json()["total"] == 0
    assert client.get("/api/summary/day", headers=BOB).json()["entries"] == []
    for method, url in [
        ("GET", base), ("GET", f"{base}/photo"), ("DELETE", base), ("DELETE", item), ("POST", f"{base}/repeat"),
    ]:  # fmt: skip
        assert client.request(method, url, headers=BOB).status_code == 404
    for method, url in [("PATCH", base), ("PATCH", item), ("POST", f"{base}/analyze")]:
        assert client.request(method, url, headers=BOB, json={}).status_code == 404
    assert "Porridge" not in client.get("/api/export.csv", headers=BOB).text


def test_login_is_required_when_a_header_is_configured(client: TestClient) -> None:
    assert client.get("/api/meals", headers={"Remote-User": " "}).status_code == 401
    assert client.get("/api/health", headers={"Remote-User": ""}).status_code == 200
    assert client.get("/api/config", headers={"Remote-User": "Anna"}).json()["user"] == "anna"


def test_other_websites_cannot_write(client: TestClient) -> None:
    headers = {"Sec-Fetch-Site": "cross-site"}
    assert client.put("/api/profile", json={}, headers=headers).status_code == 403
    assert client.get("/api/profile", headers=headers).status_code == 200


# --- filters -------------------------------------------------------------------------------------------------


def test_filters(client: TestClient, fake: FakeOpenRouter, add_meal) -> None:
    a = add_meal(eaten_at="2026-06-01T08:00:00", note="mit 100% Hafer")
    fake.answer = meal_answer(
        title="Chips",
        items=[{"name": "Kartoffelchips", "grams": 100, "category": "snack", "nova": 4,
                "per_100g": {"kcal": 540, "fat": 35, "sat_fat": 14, "carbs": 50, "salt": 1.8, "fiber": 2}}],
    )  # fmt: skip
    b = add_meal(eaten_at="2026-06-02T23:30:00")
    client.patch(f"/api/meals/{a['id']}", json={"favorite": True})

    def ids(**params: object) -> list[int]:
        return [m["id"] for m in client.get("/api/meals", params=params).json()["meals"]]

    assert ids() == [b["id"], a["id"]]  # newest first
    assert ids(**{"from": "2026-06-02"}) == [b["id"]]
    assert ids(to="2026-06-01") == [a["id"]]
    assert ids(**{"from": "2026-06-02", "to": "2026-06-02"}) == [b["id"]]
    assert ids(meal_type="breakfast") == [a["id"]]
    assert ids(q="chips") == [b["id"]]
    assert ids(q="blaubeer") == [a["id"]]  # an ingredient
    assert ids(q="100%") == [a["id"]]  # the note; % is no wildcard
    assert ids(q="%") == [a["id"]]
    assert ids(min_score=65) == [a["id"]]
    assert ids(max_score=34) == [b["id"]]
    assert ids(favorite=True) == [a["id"]]
    assert ids(favorite=False) == [b["id"]]
    page = client.get("/api/meals", params={"limit": 1, "offset": 1}).json()
    assert (page["total"], [m["id"] for m in page["meals"]]) == (2, [a["id"]])
    assert client.get("/api/meals", params={"limit": 1000}).status_code == 422


# --- overviews, coach, profile, export -----------------------------------------------------------------------


def test_day_and_week(client: TestClient, add_meal) -> None:
    add_meal(eaten_at="2026-06-01T08:00:00")
    add_meal(eaten_at="2026-06-03T08:00:00")
    day = client.get("/api/summary/day", params={"date": "2026-06-01"}).json()
    assert day["meals"] == 1
    assert day["score"]["grade"] == "sehr gesund"
    assert len(day["entries"]) == 1
    assert {"iron", "calcium"} <= {g["key"] for g in day["advice"]["gaps"]}
    week = client.get("/api/summary/week", params={"date": "2026-06-04"}).json()
    assert (week["start"], week["end"]) == ("2026-06-01", "2026-06-07")
    assert week["days_counted"] == 2
    assert [d["kcal"] for d in week["days"]] == [268, 0, 268, 0, 0, 0, 0]
    assert client.get("/api/summary/day").json()["running"] is True
    assert client.get("/api/summary/week").json()["meals"] == 0


def test_coach_is_stored(client: TestClient, fake: FakeOpenRouter, add_meal) -> None:
    client.put("/api/profile", json={"diet": "vegan", "avoid": "Erdnuss", "weight_kg": 81.5})
    assert client.get("/api/coach").json() is None
    add_meal()
    plan = client.post("/api/coach").json()
    assert plan["ideas"][0]["title"] == "Linsensalat"
    assert client.get("/api/coach").json()["intro"] == plan["intro"]
    sent = fake.requests[-1]["messages"][1]["content"][0]["text"]
    assert "Erdnuss" in sent and "vegan" in sent and "Porridge" in sent
    # neither the name nor the body data leave the house
    assert "anna" not in sent and "81.5" not in sent
    client.post("/api/coach")
    fake.replies = [httpx.Response(402)]
    failed = client.post("/api/coach")
    assert failed.status_code == 502
    assert "Guthaben" in failed.json()["detail"]


def test_profile(client: TestClient) -> None:
    assert client.get("/api/config").json()["has_profile"] is False
    body = {"sex": "f", "birth_year": 1996, "height_cm": 168, "weight_kg": 62, "goal": "lose"}
    saved = client.put("/api/profile", json=body).json()
    assert saved["weight_kg"] == 62
    assert 1500 < saved["kcal_calculated"] < 2000
    assert client.get("/api/profile").json() == saved
    assert client.get("/api/config").json()["has_profile"] is True
    assert client.put("/api/profile", json={"weight_kg": 5}).status_code == 422
    assert client.put("/api/profile", json={"kcal_target": 300}).status_code == 422


def test_profile_with_birth_date(client: TestClient) -> None:
    saved = client.put("/api/profile", json={"birth_date": "1994-08-02", "diet": "vegetarian"}).json()
    assert saved["birth_date"] == "1994-08-02"
    assert saved["diet"] == "vegetarian"
    assert client.put("/api/profile", json={"birth_date": "2024-01-01"}).status_code == 422


def test_the_analysis_knows_the_diet(client: TestClient, fake: FakeOpenRouter, add_meal) -> None:
    client.put("/api/profile", json={"diet": "vegetarian", "avoid": "Laktose", "weight_kg": 71})
    add_meal()
    sent = str(fake.requests[-1])
    assert "Ernährungsweise: vegetarisch" in sent
    assert "Laktose" in sent
    assert "71" not in sent.split("base64")[0]  # body data stay here


def test_every_login_has_its_own_profile_and_diary(client: TestClient, add_meal) -> None:
    client.put("/api/profile", json={"weight_kg": 70})
    client.put("/api/profile", json={"weight_kg": 55}, headers=BOB)
    add_meal()
    assert client.get("/api/profile").json()["weight_kg"] == 70
    assert client.get("/api/profile", headers=BOB).json()["weight_kg"] == 55
    assert client.get("/api/meals", headers=BOB).json()["total"] == 0


def test_two_logins_of_one_person_share_a_diary(settings: Settings, fake: FakeOpenRouter) -> None:
    shared = replace(settings, user_aliases="anna_mail.example = Anna , broken, =x")
    assert shared.aliases == {"anna_mail.example": "anna"}
    with TestClient(create_app(shared)) as c:
        c.put("/api/profile", json={"weight_kg": 61}, headers={"Remote-User": "Anna_mail.example"})
        assert c.get("/api/profile", headers={"Remote-User": "anna"}).json()["weight_kg"] == 61


def test_config_shows_use_and_cost(client: TestClient, add_meal) -> None:
    add_meal()
    result = client.get("/api/config").json()
    assert result["calls_today"] == 1
    assert result["cost_month_usd"] == 0.002
    assert result["ai_ready"] is True
    assert "test-key" not in str(result)


def test_export(client: TestClient, fake: FakeOpenRouter, add_meal) -> None:
    fake.answer = meal_answer(title="=1+1")
    meal = add_meal(eaten_at="2026-06-01T08:00:00")
    empty = add_meal(eaten_at="2026-06-02T08:00:00")
    for item in empty["items"]:
        client.delete(f"/api/meals/{empty['id']}/items/{item['id']}")
    response = client.get("/api/export.csv")
    rows = list(csv.DictReader(io.StringIO(response.text.removeprefix("\ufeff"))))
    assert rows[0]["Gericht"] == "'=1+1"  # no formula
    assert rows[0]["Zeit"] == "2026-06-01 08:00"
    assert "Haferflocken 60 g" in rows[0]["Bestandteile"]
    assert float(rows[0]["Energie (kcal)"]) == meal["nutrients"]["kcal"]
    assert rows[1]["Bewertung"] == ""


# --- frontend files ------------------------------------------------------------------------------------------


def test_frontend_and_headers(tmp_path, fake: FakeOpenRouter, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<title>Tellerblick</title>")
    (tmp_path / "assets" / "a.js").write_text("1")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    with TestClient(create_app(dist=tmp_path)) as client:
        page = client.get("/")
        assert "Tellerblick" in page.text
        assert page.headers["cache-control"] == "no-cache"
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
        assert "immutable" in client.get("/assets/a.js").headers["cache-control"]
        assert client.get("/api/profile").headers["cache-control"] == "no-store"
