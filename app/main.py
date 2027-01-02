"""HTTP API and the static frontend."""

from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
)
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app import body as body_data
from app import foods, habits, images, nutrients, push, reminders, scoring, service, summary
from app.ai import AiError, OpenRouter
from app.config import Settings, load
from app.db import init_db, make_engine
from app.models import (
    AiCall,
    CoachPlan,
    Meal,
    MealItem,
    Photo,
    Profile,
    PushDevice,
    ReminderSettings,
    Sport,
    Weight,
    now,
)

DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
MealType = Literal["breakfast", "lunch", "dinner", "snack"]
CSP = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


# --- request bodies -------------------------------------------------------------------------------------------


class ProfileIn(BaseModel):
    sex: Literal["m", "f", "x"] = "x"
    birth_year: int = Field(1990, ge=1900, le=2020)
    birth_date: date | None = Field(None, ge=date(1900, 1, 1), le=date(2020, 12, 31))
    height_cm: float = Field(172, ge=100, le=250)
    weight_kg: float = Field(72, ge=30, le=350)
    activity: Literal["low", "medium", "high"] = "medium"
    goal: Literal["lose", "keep", "gain"] = "keep"
    diet: nutrients.Diet = "omnivore"
    avoid: str = Field("", max_length=300)
    kcal_target: int | None = Field(None, ge=1200, le=6000)
    goal_weight_kg: float | None = Field(None, ge=30, le=350)


class MealPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=120)
    note: str | None = Field(None, max_length=1000)
    meal_type: MealType | None = None
    eaten_at: datetime | None = None
    favorite: bool | None = None


class ItemPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    grams: float | None = Field(None, gt=0, le=3000)
    food_code: str | None = Field(None, min_length=1, max_length=20)


class AnalyzeIn(BaseModel):
    note: str = Field("", max_length=1000)


class WeightIn(BaseModel):
    kg: float = Field(ge=30, le=350)


class SportIn(BaseModel):
    day: date
    kind: str
    minutes: int = Field(ge=1, le=1000)


ClockTime = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class RemindersIn(BaseModel):
    meal_time: ClockTime | None = None
    breakfast: ClockTime | None = None
    lunch: ClockTime | None = None
    dinner: ClockTime | None = None
    week: bool = False


class DeviceKeys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class DeviceIn(BaseModel):
    endpoint: str = Field(max_length=1000)
    keys: DeviceKeys


# --- dependencies ---------------------------------------------------------------------------------------------


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


def get_user(request: Request) -> str:
    settings: Settings = request.app.state.settings
    header = settings.auth_header
    if not header:
        return "default"
    user = request.headers.get(header, "").strip().lower()[:120]
    if not user:
        raise HTTPException(401, "Nicht angemeldet.")
    return settings.aliases.get(user, user)


SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[str, Depends(get_user)]

api = APIRouter(prefix="/api")


def own_meal(session: Session, user: str, meal_id: int) -> Meal:
    meal = session.get(Meal, meal_id)
    if meal is None or meal.user != user:
        raise HTTPException(404, "Diese Mahlzeit gibt es nicht.")
    return meal


def own_item(session: Session, user: str, meal_id: int, item_id: int) -> tuple[Meal, MealItem]:
    meal = own_meal(session, user, meal_id)
    item = session.get(MealItem, item_id)
    if item is None or item.meal_id != meal_id:
        raise HTTPException(404, "Diesen Bestandteil gibt es nicht.")
    return meal, item


def meal_out(meal: Meal) -> dict[str, object]:
    out = meal.model_dump(exclude={"user", "status_at", "created_at"})
    out["grade"] = scoring.grade(meal.score) if meal.score is not None else None
    return out


def meal_detail(session: Session, meal: Meal) -> dict[str, object]:
    items = service.items_of(session, [meal])
    score = scoring.score(items) if meal.status == "done" else None
    table = foods.table().by_code
    return meal_out(meal) | {
        "items": [
            {
                "id": i.id,
                "name": i.name,
                "grams": i.grams,
                "category": i.category,
                "nova": i.nova,
                "kcal": round(i.per_100g.get("kcal", 0) * i.grams / 100),
                # Name in the nutrient table, null: values estimated by the model
                "source": table[i.food_code].name if i.food_code in table else None,
            }
            for i in items
        ],
        "reasons": score.reasons if score else [],
    }


# --- meta -----------------------------------------------------------------------------------------------------


@api.get("/health")
def health(session: SessionDep) -> dict[str, str]:
    session.exec(text("SELECT 1"))  # type: ignore[call-overload]
    return {"status": "ok"}


@api.get("/config")
def config(settings: SettingsDep, session: SessionDep, user: UserDep) -> dict[str, object]:
    month = now().astimezone(settings.tz).date().replace(day=1)
    start, _ = summary.day_bounds(month, settings.tz)
    cost = session.exec(
        select(func.coalesce(func.sum(AiCall.cost_usd), 0)).where(
            AiCall.user == user, col(AiCall.created_at) >= start
        )
    ).one()
    return {
        "user": user,
        "today": summary.local_day(now(), settings.tz).isoformat(),
        "ai_ready": bool(settings.openrouter_api_key),
        "model": settings.openrouter_model,
        "calls_today": service.calls_today(session, user, settings.tz),
        "calls_limit": settings.max_analyses_per_day,
        "cost_month_usd": round(float(cost), 4),
        "has_profile": session.get(Profile, user) is not None,
    }


@api.get("/profile")
def read_profile(settings: SettingsDep, session: SessionDep, user: UserDep) -> dict[str, object]:
    profile = service.get_profile(session, user)
    today = now().astimezone(settings.tz).date()
    return profile.model_dump(exclude={"user"}) | {"kcal_calculated": nutrients.energy_target(profile, today)}


@api.put("/profile")
def write_profile(
    body: ProfileIn, settings: SettingsDep, session: SessionDep, user: UserDep
) -> dict[str, object]:
    before = session.get(Profile, user)
    if before is None or before.weight_kg != body.weight_kg:
        body_data.save_weight(session, user, now().astimezone(settings.tz).date(), body.weight_kg)
    session.merge(Profile(user=user, **body.model_dump()))
    session.commit()
    return read_profile(settings, session, user)


# --- meals ----------------------------------------------------------------------------------------------------


@api.post("/meals", status_code=201)
def create_meal(
    request: Request,
    background: BackgroundTasks,
    settings: SettingsDep,
    session: SessionDep,
    user: UserDep,
    response: Response,
    client_id: Annotated[str, Form(min_length=8, max_length=64)],
    photo: Annotated[bytes | None, File()] = None,
    note: Annotated[str, Form(max_length=1000)] = "",
    eaten_at: Annotated[datetime | None, Form()] = None,
    meal_type: Annotated[MealType | None, Form()] = None,
) -> dict[str, object]:
    known = session.exec(select(Meal).where(Meal.user == user, Meal.client_id == client_id)).first()
    if known:  # the phone lost the answer and sends again
        response.status_code = 200
        return meal_out(known)
    if not photo and not note.strip():
        raise HTTPException(422, "Bitte ein Foto oder eine Beschreibung angeben.")
    prepared = None
    if photo:
        if len(photo) > settings.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"Das Bild ist größer als {settings.max_upload_mb} MB.")
        try:
            prepared = images.prepare(photo)
        except images.ImageError as exc:
            raise HTTPException(422, str(exc)) from exc
    moment = eaten_at or now()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=settings.tz)
    # A phone with a wrong clock must not hide the meal in the future.
    moment = min(moment.astimezone(UTC), now())
    meal = Meal(
        user=user,
        client_id=client_id,
        eaten_at=moment,
        meal_type=meal_type or service.guess_meal_type(moment, settings.tz),
        note=note.strip(),
        has_photo=prepared is not None,
    )
    session.add(meal)
    try:
        session.flush()
        if prepared:
            session.add(Photo(meal_id=meal.id, full=prepared[0], thumb=prepared[1]))
        session.commit()
    except IntegrityError as exc:  # the same upload arrived twice at the same moment
        session.rollback()
        raise HTTPException(409, "Diese Mahlzeit wird gerade gespeichert.") from exc
    session.refresh(meal)
    state = request.app.state
    background.add_task(service.analyze_meal, state.engine, settings, state.ai, meal.id)
    return meal_out(meal)


@api.get("/meals")
def list_meals(
    settings: SettingsDep,
    session: SessionDep,
    user: UserDep,
    first: Annotated[date | None, Query(alias="from")] = None,
    last: Annotated[date | None, Query(alias="to")] = None,
    meal_type: MealType | None = None,
    q: Annotated[str, Query(max_length=100)] = "",
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    max_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    favorite: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, object]:
    service.expire_stale(session, user)
    where = [col(Meal.user) == user]
    if first:
        where.append(col(Meal.eaten_at) >= summary.day_bounds(first, settings.tz)[0])
    if last:
        where.append(col(Meal.eaten_at) < summary.day_bounds(last, settings.tz)[1])
    if meal_type:
        where.append(col(Meal.meal_type) == meal_type)
    if q.strip():
        term = q.strip()
        in_items = select(MealItem.meal_id).where(col(MealItem.name).icontains(term, autoescape=True))
        where.append(
            or_(
                col(Meal.title).icontains(term, autoescape=True),
                col(Meal.note).icontains(term, autoescape=True),
                col(Meal.id).in_(in_items),
            )
        )
    if min_score is not None:
        where.append(col(Meal.score) >= min_score)
    if max_score is not None:
        where.append(col(Meal.score) <= max_score)
    if favorite is not None:
        where.append(col(Meal.favorite) == favorite)
    total = session.exec(select(func.count()).select_from(Meal).where(*where)).one()
    order = (col(Meal.eaten_at).desc(), col(Meal.id).desc())
    meals = session.exec(select(Meal).where(*where).order_by(*order).offset(offset).limit(limit))
    return {"total": total, "meals": [meal_out(m) for m in meals]}


@api.get("/meals/{meal_id}")
def read_meal(meal_id: int, session: SessionDep, user: UserDep) -> dict[str, object]:
    service.expire_stale(session, user)
    return meal_detail(session, own_meal(session, user, meal_id))


@api.patch("/meals/{meal_id}")
def patch_meal(
    meal_id: int, body: MealPatch, settings: SettingsDep, session: SessionDep, user: UserDep
) -> dict[str, object]:
    meal = own_meal(session, user, meal_id)
    for name, value in body.model_dump(exclude_none=True).items():
        if name == "eaten_at":
            value = value if value.tzinfo else value.replace(tzinfo=settings.tz)
            value = min(value.astimezone(UTC), now())
        setattr(meal, name, value)
    session.add(meal)
    session.commit()
    return meal_detail(session, meal)


@api.delete("/meals/{meal_id}", status_code=204)
def delete_meal(meal_id: int, session: SessionDep, user: UserDep) -> None:
    session.delete(own_meal(session, user, meal_id))  # items and photo go with it (ON DELETE CASCADE)
    session.commit()


@api.post("/meals/{meal_id}/analyze", status_code=202)
def analyze_again(
    meal_id: int,
    body: AnalyzeIn,
    request: Request,
    background: BackgroundTasks,
    settings: SettingsDep,
    session: SessionDep,
    user: UserDep,
) -> dict[str, object]:
    service.expire_stale(session, user)
    meal = own_meal(session, user, meal_id)
    if meal.status == "pending":
        raise HTTPException(409, "Die Analyse läuft schon.")
    if body.note.strip():
        meal.note = body.note.strip()
    meal.status, meal.status_at, meal.error = "pending", now(), ""
    session.add(meal)
    session.commit()
    session.refresh(meal)
    state = request.app.state
    background.add_task(service.analyze_meal, state.engine, settings, state.ai, meal.id)
    return meal_out(meal)


@api.post("/meals/{meal_id}/repeat", status_code=201)
def repeat_meal(meal_id: int, settings: SettingsDep, session: SessionDep, user: UserDep) -> dict[str, object]:
    """Eaten again: copies the values, no new analysis and no cost."""
    old = own_meal(session, user, meal_id)
    if old.status != "done":
        raise HTTPException(409, "Diese Mahlzeit ist noch nicht analysiert.")
    moment = now()
    meal = Meal(
        **old.model_dump(
            exclude={"id", "client_id", "eaten_at", "created_at", "status_at", "meal_type", "favorite"}
        ),
        client_id=f"repeat-{old.id}-{moment.timestamp()}",
        eaten_at=moment,
        meal_type=service.guess_meal_type(moment, settings.tz),
    )
    session.add(meal)
    session.flush()
    for item in service.items_of(session, [old]):
        session.add(MealItem(**item.model_dump(exclude={"id", "meal_id"}), meal_id=meal.id))
    photo = session.get(Photo, old.id)
    if photo:
        session.add(Photo(meal_id=meal.id, full=photo.full, thumb=photo.thumb))
    session.commit()
    session.refresh(meal)
    return meal_out(meal)


@api.get("/meals/{meal_id}/photo")
def read_photo(
    meal_id: int, session: SessionDep, user: UserDep, size: Literal["full", "thumb"] = "thumb"
) -> Response:
    own_meal(session, user, meal_id)
    data = session.exec(select(getattr(Photo, size)).where(Photo.meal_id == meal_id)).first()
    if data is None:
        raise HTTPException(404, "Zu dieser Mahlzeit gibt es kein Foto.")
    return Response(
        data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=2592000, immutable"}
    )


@api.patch("/meals/{meal_id}/items/{item_id}")
def patch_item(
    meal_id: int, item_id: int, body: ItemPatch, session: SessionDep, user: UserDep
) -> dict[str, object]:
    meal, item = own_item(session, user, meal_id, item_id)
    if body.food_code:
        food = foods.table().by_code.get(body.food_code)
        if food is None:
            raise HTTPException(422, "Dieses Lebensmittel gibt es nicht.")
        item.recognized = item.recognized or item.name
        item.name, item.food_code = food.name, food.code
        item.per_100g = nutrients.clean(dict(food.per_100g))
        item.category = foods.category(food, item.category)
    if body.name:
        item.name = body.name
    if body.grams:
        item.grams, item.corrected = body.grams, True
    session.add(item)
    service.refresh_totals(session, meal)
    session.commit()
    return meal_detail(session, meal)


@api.delete("/meals/{meal_id}/items/{item_id}")
def delete_item(meal_id: int, item_id: int, session: SessionDep, user: UserDep) -> dict[str, object]:
    meal, item = own_item(session, user, meal_id, item_id)
    session.delete(item)
    service.refresh_totals(session, meal)
    session.commit()
    return meal_detail(session, meal)


# --- overviews ------------------------------------------------------------------------------------------------


@api.get("/summary/day")
def day(
    settings: SettingsDep, session: SessionDep, user: UserDep, date: date | None = None
) -> dict[str, object]:
    service.expire_stale(session, user)
    today = summary.local_day(now(), settings.tz)
    chosen = date or today
    meals, items = service.day_data(session, user, chosen, chosen, settings.tz)
    sports = body_data.sports_between(session, user, chosen, chosen)
    burned = sum(s.kcal for s in sports)
    result = summary.day_summary(chosen, today, meals, items, service.get_profile(session, user), burned)
    return result | {
        "entries": [meal_out(m) for m in meals],
        "sports": [body_data.sport_out(s) for s in sports],
    }


@api.get("/summary/week")
def week(
    settings: SettingsDep, session: SessionDep, user: UserDep, date: date | None = None
) -> dict[str, object]:
    today = summary.local_day(now(), settings.tz)
    chosen = date or today
    monday = chosen - timedelta(days=chosen.weekday())
    sunday = monday + timedelta(days=6)
    meals, items = service.day_data(session, user, monday, sunday, settings.tz)
    burned = body_data.burned_by_day(session, user, monday, sunday)
    profile = service.get_profile(session, user)
    return summary.week_summary(monday, today, meals, items, profile, settings.tz, burned)


@api.get("/coach")
def read_coach(settings: SettingsDep, session: SessionDep, user: UserDep) -> dict[str, object] | None:
    today = summary.local_day(now(), settings.tz)
    plan = session.exec(select(CoachPlan).where(CoachPlan.user == user, CoachPlan.day == today)).first()
    return plan.model_dump(exclude={"id", "user"}) if plan else None


@api.post("/coach")
async def make_coach(
    request: Request, settings: SettingsDep, session: SessionDep, user: UserDep
) -> dict[str, object]:
    today = summary.local_day(now(), settings.tz)
    try:
        call = service.book_call(session, settings, user, "coach")
        situation = service.coach_situation(session, user, today, settings.tz)
        coach, cost = await request.app.state.ai.coach(situation)
    except service.LimitReached as exc:
        raise HTTPException(429, str(exc)) from exc
    except AiError as exc:
        raise HTTPException(502, str(exc)) from exc
    return service.save_plan(session, user, today, call.id or 0, coach, cost).model_dump(
        exclude={"id", "user"}
    )


def _cell(value: object) -> object:
    """A spreadsheet would run a text that starts like this as a formula."""
    return f"'{value}" if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


@api.get("/export.csv")
def export(settings: SettingsDep, session: SessionDep, user: UserDep) -> Response:
    out = io.StringIO()
    writer = csv.writer(out)
    names = [f"{n.label} ({n.unit})" for n in nutrients.NUTRIENTS]
    writer.writerow(["Zeit", "Art", "Gericht", "Bestandteile", "Punkte", "Bewertung", *names])
    meals = list(
        session.exec(
            select(Meal).where(Meal.user == user, Meal.status == "done").order_by(col(Meal.eaten_at))
        )
    )
    parts: dict[int, list[str]] = {}
    for item in service.items_of(session, meals):
        parts.setdefault(item.meal_id, []).append(f"{item.name} {item.grams:g} g")
    for m in meals:
        row = [
            m.eaten_at.astimezone(settings.tz).strftime("%Y-%m-%d %H:%M"),
            m.meal_type,
            m.title,
            ", ".join(parts.get(m.id or 0, [])),
            m.score,
            scoring.grade(m.score) if m.score is not None else "",
            *(m.nutrients.get(k, 0) for k in nutrients.KEYS),
        ]
        writer.writerow([_cell(v) for v in row])
    # The BOM makes Excel read the umlauts.
    return Response(
        "\ufeff" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tellerblick.csv"'},
    )


# --- foods and habits -----------------------------------------------------------------------------------------


@api.get("/foods")
def search_foods(
    _: UserDep, q: Annotated[str, Query(min_length=2, max_length=100)]
) -> list[dict[str, object]]:
    return [
        {"code": f.code, "name": f.name, "kcal": round(f.per_100g["kcal"])} for f in foods.table().search(q)
    ]


@api.get("/habits")
def read_habits(session: SessionDep, user: UserDep) -> dict[str, object]:
    return {"portions": habits.portions(session, user), "dishes": habits.dishes(session, user)}


# --- weight and sport -----------------------------------------------------------------------------------------


def not_in_future(day: date, settings: Settings) -> None:
    if day > summary.local_day(now(), settings.tz):
        raise HTTPException(422, "Dieser Tag liegt in der Zukunft.")


@api.get("/body")
def read_body(
    settings: SettingsDep,
    session: SessionDep,
    user: UserDep,
    days: Annotated[int, Query(ge=7, le=3700)] = 90,
) -> dict[str, object]:
    today = summary.local_day(now(), settings.tz)
    profile = service.get_profile(session, user)
    entries = body_data.weights(session, user, today - timedelta(days=days))
    pace = body_data.trend(entries, today)
    return {
        "weights": [{"day": w.day, "kg": w.kg} for w in entries],
        "current": profile.weight_kg,
        "goal": profile.goal_weight_kg,
        "trend": pace,
        "goal_day": body_data.goal_day(profile.weight_kg, profile.goal_weight_kg, pace, today),
        "kinds": [{"kind": k, "label": label} for k, (label, _) in body_data.SPORTS.items()],
    }


@api.put("/weight/{day}", status_code=204)
def write_weight(
    day: date, body: WeightIn, settings: SettingsDep, session: SessionDep, user: UserDep
) -> None:
    not_in_future(day, settings)
    body_data.save_weight(session, user, day, body.kg)
    session.commit()


@api.delete("/weight/{day}", status_code=204)
def delete_weight(day: date, session: SessionDep, user: UserDep) -> None:
    entry = session.exec(select(Weight).where(Weight.user == user, Weight.day == day)).first()
    if entry is None:
        raise HTTPException(404, "Für diesen Tag gibt es kein Gewicht.")
    session.delete(entry)
    session.flush()
    body_data.use_newest(session, user)
    session.commit()


@api.post("/sport", status_code=201)
def add_sport(body: SportIn, settings: SettingsDep, session: SessionDep, user: UserDep) -> dict[str, object]:
    not_in_future(body.day, settings)
    if body.kind not in body_data.SPORTS:
        raise HTTPException(422, "Diese Sportart gibt es nicht.")
    kcal = body_data.burned(body.kind, body.minutes, service.get_profile(session, user).weight_kg)
    entry = Sport(user=user, kcal=kcal, **body.model_dump())
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return body_data.sport_out(entry)


@api.delete("/sport/{sport_id}", status_code=204)
def delete_sport(sport_id: int, session: SessionDep, user: UserDep) -> None:
    entry = session.get(Sport, sport_id)
    if entry is None or entry.user != user:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
    session.delete(entry)
    session.commit()


# --- reminders ------------------------------------------------------------------------------------------------


@api.get("/reminders")
def read_reminders(settings: SettingsDep, session: SessionDep, user: UserDep) -> dict[str, object]:
    wanted = session.get(ReminderSettings, user) or ReminderSettings(user=user)
    devices = session.exec(select(func.count()).select_from(PushDevice).where(PushDevice.user == user)).one()
    return {
        "available": settings.reminders,
        "key": push.public_text(push.private_key(session)) if settings.reminders else "",
        "devices": devices,
        "meal_time": wanted.meal_time,
        "breakfast": wanted.breakfast,
        "lunch": wanted.lunch,
        "dinner": wanted.dinner,
        "week": wanted.week,
    }


@api.put("/reminders", status_code=204)
def write_reminders(body: RemindersIn, session: SessionDep, user: UserDep) -> None:
    wanted = session.get(ReminderSettings, user) or ReminderSettings(user=user)
    # Only what was sent: an app from before the update does not know all of them
    wanted.sqlmodel_update(body.model_dump(exclude_unset=True))
    session.add(wanted)
    session.commit()


@api.post("/reminders/device", status_code=204)
def add_device(body: DeviceIn, session: SessionDep, user: UserDep) -> None:
    if not push.allowed(body.endpoint):
        raise HTTPException(422, "Dieser Browser wird nicht unterstützt.")
    try:
        push.read_point(push.decode(body.keys.p256dh))
        valid = len(push.decode(body.keys.auth)) == 16
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(422, "Die Anmeldung des Browsers ist ungültig.")
    known = session.exec(select(PushDevice).where(PushDevice.endpoint == body.endpoint)).first()
    # The same phone with another login: the messages follow the person who is logged in
    device = known or PushDevice(user=user, endpoint=body.endpoint, p256dh="", auth="")
    device.user, device.p256dh, device.auth = user, body.keys.p256dh, body.keys.auth
    session.add(device)
    session.commit()


@api.post("/reminders/test")
async def test_reminder(request: Request, settings: SettingsDep, user: UserDep) -> dict[str, int]:
    today = summary.local_day(now(), settings.tz)
    text = "So sehen deine Erinnerungen aus."
    message = reminders.Message(user, "test", today, "Tellerblick", text, "/#/profil")
    state = request.app.state
    return {"sent": await reminders.deliver(state.engine, state.push, message)}


# --- app ------------------------------------------------------------------------------------------------------


def create_app(settings: Settings | None = None, ai: OpenRouter | None = None, dist: Path = DIST) -> FastAPI:
    settings = settings or load()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(app.state.engine)
        state = app.state
        task = (
            asyncio.create_task(reminders.loop(state.engine, settings, state.push))
            if settings.reminders
            else None
        )
        yield
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await state.push.close()
        await app.state.ai.close()
        app.state.engine.dispose()

    app = FastAPI(
        title="Tellerblick", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json"
    )
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url)
    app.state.ai = ai or OpenRouter(settings)
    app.state.push = push.Push(settings.push_contact)

    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        # The login lives in a cookie of the reverse proxy: no other website may write with it.
        if request.method not in ("GET", "HEAD") and request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Anfrage von einer fremden Seite."}, 403)
        response: Response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path.startswith("/assets/"):
            cache = "public, max-age=31536000, immutable"  # the file name contains a hash
        else:
            cache = "no-store" if request.url.path.startswith("/api/") else "no-cache"
        response.headers.setdefault("Cache-Control", cache)
        return response

    app.include_router(api)
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app
