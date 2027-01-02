"""Reminders on the phone: a meal that was not entered, nothing entered today, or a nutrient that is missing this week. No AI, no cost."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, select
from starlette.concurrency import run_in_threadpool

from app import push, service, summary
from app.config import Settings
from app.models import PushDevice, ReminderLog, ReminderSettings, now

log = logging.getLogger("tellerblick")

EVERY = 300  # seconds
# An instance that starts late still reminds, but nobody wants the message of noon in the evening
WINDOW = timedelta(hours=2)
WEEK_DAY = 3  # Thursday: enough entries to judge, enough days left to change something
WEEK_TIME = time(17, 0)
MIN_DAYS = 3
# Food hardly covers vitamin D: the same message every week would only be noise
NOT_WORTH_IT = {"vit_d"}
MEALS = {"breakfast": "Frühstück", "lunch": "Mittagessen", "dinner": "Abendessen"}


@dataclass(frozen=True)
class Message:
    user: str
    kind: str
    day: date
    title: str
    body: str
    url: str


def _due(at: time, moment: datetime) -> bool:
    start = datetime.combine(moment.date(), at, moment.tzinfo)
    return start <= moment < start + WINDOW


def week_message(session: Session, settings: Settings, user: str, today: date) -> Message | None:
    first = today - timedelta(days=6)
    meals, items = service.day_data(session, user, first, today, settings.tz)
    profile = service.get_profile(session, user)
    week = summary.week_summary(first, today, meals, items, profile, settings.tz)
    gaps = [g for g in week["advice"]["gaps"] if g["key"] not in NOT_WORTH_IT]  # type: ignore[index]
    if int(str(week["days_counted"])) < MIN_DAYS or not gaps:
        return None
    gap = gaps[0]
    body = f"Du liegst bei {gap['percent']} % vom Ziel. Gut dafür: {', '.join(gap['foods'][:3])}."
    return Message(user, "week", today, f"{gap['label']} fehlt diese Woche", body, "/#/woche")


def missing_meals(
    session: Session, settings: Settings, wanted: ReminderSettings, local: datetime
) -> list[Message]:
    """One message for each meal whose time has come and that is not in the diary of today."""
    due = {
        kind: name
        for kind, name in MEALS.items()
        if (at := getattr(wanted, kind)) and _due(time.fromisoformat(at), local)
    }
    if not due:
        return []
    today = local.date()
    meals, _ = service.day_data(session, wanted.user, today, today, settings.tz)
    # A snack at noon counts as lunch: what it is called does not matter, only that it was entered
    there = {m.meal_type for m in meals} | {service.guess_meal_type(m.eaten_at, settings.tz) for m in meals}
    text = "Foto machen oder kurz beschreiben. Nichts gegessen? Dann ist alles gut."
    return [
        Message(wanted.user, kind, today, f"{name} noch nicht erfasst", text, "/#/heute")
        for kind, name in due.items()
        if kind not in there
    ]


def due_messages(session: Session, settings: Settings, moment: datetime) -> list[Message]:
    local = moment.astimezone(settings.tz)
    today = local.date()
    result = []
    for wanted in session.exec(select(ReminderSettings)):
        missing = missing_meals(session, settings, wanted, local)
        result.extend(missing)
        # One message is enough when both have their time now
        if not missing and wanted.meal_time and _due(time.fromisoformat(wanted.meal_time), local):
            meals, _ = service.day_data(session, wanted.user, today, today, settings.tz)
            if not meals:
                text = "Ein Foto genügt, den Rest macht Tellerblick."
                result.append(
                    Message(wanted.user, "meal", today, "Heute noch nichts eingetragen", text, "/#/heute")
                )
        if wanted.week and today.weekday() == WEEK_DAY and _due(WEEK_TIME, local):
            message = week_message(session, settings, wanted.user, today)
            if message:
                result.append(message)
    return result


def claim(session: Session, message: Message) -> bool:
    """The first instance that writes the row sends; the unique key keeps the other one quiet."""
    session.add(ReminderLog(user=message.user, day=message.day, kind=message.kind))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return False
    return True


def _collect(engine: Engine, settings: Settings, moment: datetime) -> list[Message]:
    with Session(engine) as session:
        return [m for m in due_messages(session, settings, moment) if claim(session, m)]


async def deliver(engine: Engine, sender: push.Push, message: Message) -> int:
    """To all devices of the person. Returns how many took it."""

    def prepare() -> tuple[object, list[PushDevice]]:
        with Session(engine) as session:
            key = push.private_key(session)
            devices = list(session.exec(select(PushDevice).where(PushDevice.user == message.user)))
            session.expunge_all()
            return key, devices

    def forget(ids: list[int | None]) -> None:
        with Session(engine) as session:
            session.exec(delete(PushDevice).where(col(PushDevice.id).in_(ids)))
            session.commit()

    key, devices = await run_in_threadpool(prepare)
    content = {"title": message.title, "body": message.body, "url": message.url, "tag": message.kind}
    gone = []
    for d in devices:
        if not await sender.send(key, d.endpoint, d.p256dh, d.auth, content):  # type: ignore[arg-type]
            gone.append(d.id)
    if gone:
        await run_in_threadpool(forget, gone)
    return len(devices) - len(gone)


async def run_once(engine: Engine, settings: Settings, sender: push.Push, moment: datetime) -> int:
    messages = await run_in_threadpool(_collect, engine, settings, moment)
    for message in messages:
        await deliver(engine, sender, message)
    return len(messages)


async def loop(engine: Engine, settings: Settings, sender: push.Push, every: float = EVERY) -> None:
    while True:
        try:
            await run_once(engine, settings, sender, now())
        except Exception:  # a database restart must not end the reminders for good
            log.exception("reminders failed, next try in %s seconds", every)
        await asyncio.sleep(every)
