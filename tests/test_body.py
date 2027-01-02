"""Weight, sport and reminders."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import body, push, reminders
from app.main import create_app
from app.models import AppKey, Weight
from tests.conftest import FakeOpenRouter

BOB = {"Remote-User": "bob"}
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc"
# Example of RFC 8291, appendix A
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"  # gitleaks:allow (published example of the RFC)
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
RFC_BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru"
    "3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)
DEVICE = {"endpoint": ENDPOINT, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}}


@pytest.fixture
def today(client: TestClient) -> date:
    return date.fromisoformat(client.get("/api/config").json()["today"])


# --- weight ---------------------------------------------------------------------------------------------------


def test_weight_history_moves_the_target(client: TestClient, today: date) -> None:
    before = client.get("/api/profile").json()["kcal_calculated"]
    for days, kg in ((0, 80), (7, 81), (14, 82)):
        response = client.put(f"/api/weight/{today - timedelta(days=days)}", json={"kg": kg})
        assert response.status_code == 204
    profile = client.get("/api/profile").json()
    assert profile["weight_kg"] == 80  # the newest day counts, not the last one entered
    assert profile["kcal_calculated"] > before
    result = client.get("/api/body").json()
    assert [w["kg"] for w in result["weights"]] == [82, 81, 80]
    assert result["trend"] == -1
    assert result["goal_day"] is None
    assert client.get("/api/body", headers=BOB).json()["weights"] == []

    client.put(f"/api/weight/{today}", json={"kg": 79})
    assert len(client.get("/api/body").json()["weights"]) == 3
    assert client.delete(f"/api/weight/{today}").status_code == 204
    assert client.get("/api/profile").json()["weight_kg"] == 81
    assert client.delete(f"/api/weight/{today}").status_code == 404
    client.delete(f"/api/weight/{today - timedelta(days=7)}")
    client.delete(f"/api/weight/{today - timedelta(days=14)}")
    assert client.get("/api/profile").json()["weight_kg"] == 82  # nothing left: the last known one stays


def test_bad_weights(client: TestClient, today: date) -> None:
    assert client.put(f"/api/weight/{today}", json={"kg": 7}).status_code == 422
    assert client.put(f"/api/weight/{today + timedelta(days=1)}", json={"kg": 70}).status_code == 422


def test_weight_in_the_profile_is_part_of_the_history(client: TestClient) -> None:
    form = {"weight_kg": 70, "goal_weight_kg": 65}
    client.put("/api/profile", json=form)
    client.put("/api/profile", json=form | {"goal": "lose"})
    result = client.get("/api/body").json()
    assert [w["kg"] for w in result["weights"]] == [70]
    assert (result["current"], result["goal"]) == (70, 65)


def entries(*pairs: tuple[int, float]) -> list[Weight]:
    return [Weight(user="a", day=date(2026, 6, 30) - timedelta(days=d), kg=kg) for d, kg in pairs]


def test_trend_needs_enough_days() -> None:
    day = date(2026, 6, 30)
    assert body.trend([], day) is None
    assert body.trend(entries((2, 70), (1, 71), (0, 72)), day) is None
    assert body.trend(entries((60, 90), (50, 80), (0, 70)), day) is None
    assert body.trend(entries((14, 71), (7, 70.5), (0, 70)), day) == -0.5


def test_goal_day() -> None:
    day = date(2026, 6, 30)
    assert body.goal_day(70, 68, -0.5, day) == day + timedelta(weeks=4)
    for goal, pace in ((None, -0.5), (68, None), (68, 0.5), (68, -0.01), (30, -0.1)):
        assert body.goal_day(70, goal, pace, day) is None


# --- sport ----------------------------------------------------------------------------------------------------


def test_sport_raises_the_target_of_the_day(client: TestClient, today: date, add_meal) -> None:
    def kcal(path: str) -> float:
        return client.get(path).json()["nutrients"][0]["target"]

    add_meal()
    day, week = kcal("/api/summary/day"), kcal("/api/summary/week")
    entry = client.post("/api/sport", json={"day": str(today), "kind": "run", "minutes": 60})
    assert entry.status_code == 201
    assert (entry.json()["kcal"], entry.json()["label"]) == (576, "Laufen")  # (9 - 1) * 72 kg * 1 h
    summary = client.get("/api/summary/day").json()
    assert summary["burned"] == 576
    assert summary["sports"][0]["kind"] == "run"
    assert kcal("/api/summary/day") == day + 576
    result = client.get("/api/summary/week").json()
    assert result["burned"] == 576
    assert kcal("/api/summary/week") == week + 576  # only today counts so far
    assert next(d["burned"] for d in result["days"] if d["date"] == str(today)) == 576

    url = f"/api/sport/{entry.json()['id']}"
    assert client.delete(url, headers=BOB).status_code == 404
    assert client.delete(url).status_code == 204
    assert client.get("/api/summary/day").json()["burned"] == 0


@pytest.mark.parametrize("change", [{"kind": "chess"}, {"minutes": 0}, {"day": "2099-01-01"}])
def test_bad_sport(client: TestClient, today: date, change: dict[str, object]) -> None:
    entry = {"day": str(today), "kind": "run", "minutes": 30} | change
    assert client.post("/api/sport", json=entry).status_code == 422


# --- push -----------------------------------------------------------------------------------------------------


def key_from(text: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(push.decode(text), "big"), ec.SECP256R1())


def test_encryption_matches_the_standard() -> None:
    text = b"When I grow up, I want to be a watermelon"
    sender = key_from(AS_PRIVATE)
    result = push.encrypt(text, push.decode(UA_PUBLIC), push.decode(AUTH), sender, push.decode(SALT))
    assert push.encode(result) == RFC_BODY
    assert push.encrypt(text, push.decode(UA_PUBLIC), push.decode(AUTH)) != result


def test_signature_can_be_verified() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    token = push.authorization(key, ENDPOINT, "mailto:a@example.org").removeprefix("vapid t=").split(",")[0]
    signed, _, signature = token.rpartition(".")
    raw = push.decode(signature)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, signed.encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(push.decode(signed.split(".")[1]))
    assert claims["aud"] == "https://fcm.googleapis.com"


@pytest.mark.parametrize(
    ("endpoint", "ok"),
    [
        (ENDPOINT, True),
        ("https://web.push.apple.com/x", True),
        ("http://fcm.googleapis.com/x", False),
        ("https://fcm.googleapis.com:8443/x", False),
        ("https://fcm.googleapis.com@192.0.2.1/x", False),
        ("https://192.0.2.2/x", False),
        ("https://evil-push.apple.com.example.org/x", False),
        ("https://[broken", False),
    ],
)
def test_only_known_push_services(endpoint: str, ok: bool) -> None:
    assert push.allowed(endpoint) is ok


def test_two_instances_share_one_key(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = client.app.state.engine
    with Session(engine) as session:
        first = push.public_text(push.private_key(session))
        assert push.public_text(push.private_key(session)) == first
        # the other instance wrote its key between our look and our insert
        real, asked = session.get, []

        def late(*args: object, **options: object) -> object:
            asked.append(args)
            return None if len(asked) == 1 else real(*args, **options)

        monkeypatch.setattr(session, "get", late)
        session.expunge_all()
        assert push.public_text(push.private_key(session)) == first
        assert len(session.exec(select(AppKey)).all()) == 1


class PushService:
    def __init__(self) -> None:
        self.status = 201
        self.error: Exception | None = None
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error:
            raise self.error
        return httpx.Response(self.status)


@pytest.fixture
def service() -> PushService:
    return PushService()


@pytest.fixture
def phone(settings, fake: FakeOpenRouter, service: PushService, tmp_path) -> Iterator[TestClient]:
    s = replace(settings, reminders=True, database_url=f"sqlite:///{tmp_path}/push.db")
    app = create_app(s, fake.client(s), dist=tmp_path / "none")
    app.state.push = push.Push(
        "mailto:a@example.org", httpx.AsyncClient(transport=httpx.MockTransport(service))
    )
    with TestClient(app, headers={"Remote-User": "anna"}) as c:
        yield c


def test_register_and_try_out(phone: TestClient, service: PushService) -> None:
    state = phone.get("/api/reminders").json()
    assert state["available"]
    assert (state["devices"], state["meal_time"], state["week"]) == (0, None, False)
    assert len(push.decode(state["key"])) == 65
    assert phone.post("/api/reminders/test").json() == {"sent": 0}
    for _ in range(2):
        assert phone.post("/api/reminders/device", json=DEVICE).status_code == 204
    assert phone.get("/api/reminders").json()["devices"] == 1
    assert phone.post("/api/reminders/test").json() == {"sent": 1}
    request = service.requests[0]
    assert request.headers["content-encoding"] == "aes128gcm"
    assert b"Erinnerungen" not in request.content
    # the same browser with another login
    phone.post("/api/reminders/device", json=DEVICE, headers=BOB)
    assert phone.get("/api/reminders").json()["devices"] == 0


@pytest.mark.parametrize("problem", [500, httpx.ConnectError("down")])
def test_a_problem_of_the_push_service_keeps_the_device(
    phone: TestClient, service: PushService, problem: object
) -> None:
    phone.post("/api/reminders/device", json=DEVICE)
    if isinstance(problem, int):
        service.status = problem
    else:
        service.error = problem
    phone.post("/api/reminders/test")
    assert phone.get("/api/reminders").json()["devices"] == 1


def test_a_browser_that_is_gone_is_forgotten(phone: TestClient, service: PushService) -> None:
    phone.post("/api/reminders/device", json=DEVICE)
    service.status = 410
    assert phone.post("/api/reminders/test").json() == {"sent": 0}
    assert phone.get("/api/reminders").json()["devices"] == 0


@pytest.mark.parametrize(
    "device",
    [
        DEVICE | {"endpoint": "https://192.0.2.1/x"},
        DEVICE | {"keys": {"p256dh": "AAAA", "auth": AUTH}},
        DEVICE | {"keys": {"p256dh": UA_PUBLIC, "auth": "AAAA"}},
        DEVICE | {"keys": {"p256dh": "ä", "auth": AUTH}},
    ],
)
def test_bad_devices(phone: TestClient, device: dict[str, object]) -> None:
    assert phone.post("/api/reminders/device", json=device).status_code == 422


def test_switched_off(client: TestClient) -> None:
    state = client.get("/api/reminders").json()
    assert (state["available"], state["key"]) == (False, "")


# --- when to remind -------------------------------------------------------------------------------------------


def run(phone: TestClient, moment: str) -> int:
    state = phone.app.state
    at = datetime.fromisoformat(moment)
    return asyncio.run(reminders.run_once(state.engine, state.settings, FakePush(), at))


class FakePush(push.Push):
    sent: list[dict[str, str]] = []  # noqa: RUF012

    def __init__(self) -> None:
        self.sent.clear()

    async def send(self, key, endpoint, p256dh, auth, message) -> bool:  # type: ignore[no-untyped-def]
        assert isinstance(key, ec.EllipticCurvePrivateKey)
        self.sent.append(message)
        return True


def test_nothing_entered_today(phone: TestClient, add_to) -> None:
    phone.post("/api/reminders/device", json=DEVICE)
    assert phone.put("/api/reminders", json={"meal_time": "25:00"}).status_code == 422
    assert phone.put("/api/reminders", json={"meal_time": "13:00"}).status_code == 204
    assert run(phone, "2026-06-02T12:59:00+02:00") == 0
    assert run(phone, "2026-06-02T13:04:00+02:00") == 1
    assert FakePush.sent[0]["title"] == "Heute noch nichts eingetragen"
    assert run(phone, "2026-06-02T13:09:00+02:00") == 0  # once a day, whatever instance asks
    assert run(phone, "2026-06-03T15:00:00+02:00") == 0  # too late
    add_to(phone, "2026-06-04T08:00:00+02:00")
    assert run(phone, "2026-06-04T13:00:00+02:00") == 0


def test_a_meal_that_was_not_entered(phone: TestClient, add_to) -> None:
    phone.post("/api/reminders/device", json=DEVICE)
    assert phone.put("/api/reminders", json={"dinner": "7"}).status_code == 422
    times = {"breakfast": "10:00", "lunch": "14:00", "dinner": "20:00"}
    assert phone.put("/api/reminders", json=times).status_code == 204
    add_to(phone, "2026-06-02T08:00:00+02:00")
    assert run(phone, "2026-06-02T10:01:00+02:00") == 0  # breakfast is there
    assert run(phone, "2026-06-02T14:01:00+02:00") == 1
    assert FakePush.sent[0]["title"] == "Mittagessen noch nicht erfasst"
    assert run(phone, "2026-06-02T14:06:00+02:00") == 0  # only once
    assert run(phone, "2026-06-02T20:00:00+02:00") == 1
    assert FakePush.sent[0]["title"] == "Abendessen noch nicht erfasst"
    assert run(phone, "2026-06-03T12:30:00+02:00") == 0  # too late for breakfast


def test_one_message_when_a_meal_and_the_day_are_empty(phone: TestClient) -> None:
    phone.post("/api/reminders/device", json=DEVICE)
    phone.put("/api/reminders", json={"meal_time": "14:00", "lunch": "14:00"})
    assert run(phone, "2026-06-02T14:01:00+02:00") == 1


def test_an_older_app_keeps_the_meal_times(phone: TestClient) -> None:
    phone.put("/api/reminders", json={"lunch": "14:00"})
    phone.put("/api/reminders", json={"meal_time": None, "week": True})
    state = phone.get("/api/reminders").json()
    assert (state["lunch"], state["week"]) == ("14:00", True)


def test_what_is_missing_this_week(phone: TestClient, add_to, fake: FakeOpenRouter) -> None:
    phone.post("/api/reminders/device", json=DEVICE)
    phone.put("/api/reminders", json={"week": True})
    thursday = "2026-06-04T17:01:00+02:00"
    assert run(phone, thursday) == 0  # nothing to judge
    for day in (1, 2, 3):
        add_to(phone, f"2026-06-0{day}T08:00:00+02:00")
    assert run(phone, "2026-06-03T17:01:00+02:00") == 0  # not on a Wednesday
    assert run(phone, thursday) == 1
    [message] = FakePush.sent
    assert message["title"].endswith("fehlt diese Woche")
    assert "Vitamin D" not in message["title"]
    assert message["url"] == "/#/woche"


@pytest.fixture
def add_to():
    counter = iter(range(100))

    def add(client: TestClient, moment: str) -> None:
        data = {"client_id": f"day-{next(counter):05}", "note": "x", "eaten_at": moment}
        assert client.post("/api/meals", data=data).status_code == 201

    return add


async def test_the_loop_survives_errors(settings, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    async def broken(*_: object) -> int:
        calls.append(1)
        raise RuntimeError("database restarts")

    monkeypatch.setattr(reminders, "run_once", broken)
    task = asyncio.create_task(reminders.loop(None, settings, None, every=0))  # type: ignore[arg-type]
    while len(calls) < 2:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
