"""Day and week overview: totals against the targets, what is missing, what was too much."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app import nutrients, scoring
from app.models import Meal, MealItem, Profile

GAP_BELOW = 75  # percent of the target
OVER_ABOVE = 110  # percent of the limit


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Start and end in UTC; a day has 23 or 25 hours when the clocks change."""
    start = datetime.combine(day, time.min, tz)
    end = datetime.combine(day + timedelta(days=1), time.min, tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def local_day(moment: datetime, tz: ZoneInfo) -> date:
    return moment.astimezone(tz).date()


def rows(totals: dict[str, float], targets: dict[str, float]) -> list[dict[str, object]]:
    result = []
    for n in nutrients.NUTRIENTS:
        target = targets[n.key]
        percent = round(totals.get(n.key, 0) / target * 100) if target else 0
        if n.kind == "max":
            status = "over" if percent > OVER_ABOVE else "ok"
        elif n.kind == "min":
            status = "low" if percent < GAP_BELOW else "ok"
        elif n.kind == "target":
            status = "low" if percent < GAP_BELOW else "over" if percent > OVER_ABOVE else "ok"
        else:
            status = "ok"
        result.append(
            {
                "key": n.key,
                "label": n.label,
                "unit": n.unit,
                "group": n.group,
                "kind": n.kind,
                "amount": round(totals.get(n.key, 0), 2),
                "target": target,
                "percent": percent,
                "status": status,
            }
        )
    return result


def advice(table: Sequence[dict[str, object]], diet: str) -> dict[str, list[dict[str, object]]]:
    """The biggest gaps first, each with foods this person may eat."""
    gaps = []
    limits = []
    for row in table:
        n = nutrients.BY_KEY[str(row["key"])]
        entry = {k: row[k] for k in ("key", "label", "unit", "amount", "target", "percent")}
        entry["note"] = n.note
        if n.kind == "min" and row["status"] == "low":
            gaps.append(entry | {"foods": nutrients.foods_for(n, diet)})
        elif n.kind == "max" and row["status"] == "over":
            limits.append(entry)
    gaps.sort(key=lambda g: g["percent"])
    limits.sort(key=lambda g: -g["percent"])
    return {"gaps": gaps, "limits": limits, "foods": best_foods([str(g["key"]) for g in gaps], diet)}


def best_foods(keys: Sequence[str], diet: str, limit: int = 5) -> list[dict[str, object]]:
    """Foods that close several gaps at once."""
    covers: dict[str, list[str]] = {}
    for key in keys:
        n = nutrients.BY_KEY[key]
        for food in nutrients.foods_for(n, diet, limit=10):
            covers.setdefault(food, []).append(n.label)
    ranked = sorted(covers.items(), key=lambda kv: -len(kv[1]))
    return [{"name": name, "covers": labels} for name, labels in ranked[:limit]]


def _score(items: Sequence[MealItem]) -> dict[str, object] | None:
    s = scoring.score(items)
    return {"value": s.value, "grade": s.grade, "reasons": s.reasons} if s else None


def day_summary(
    day: date,
    today: date,
    meals: Sequence[Meal],
    items: Sequence[MealItem],
    profile: Profile,
    burned: int = 0,
) -> dict[str, object]:
    done = [m for m in meals if m.status == "done"]
    totals = nutrients.add([m.nutrients for m in done])
    targets = nutrients.targets(profile, day, burned)
    table = rows(totals, targets)
    return {
        "date": day.isoformat(),
        # A running day is not over yet: its gaps are "still open", not "missed".
        "running": day == today,
        "meals": len(done),
        "pending": sum(m.status == "pending" for m in meals),
        "burned": burned,
        "score": _score(items),
        "nutrients": table,
        "advice": advice(table, profile.diet) if done else {"gaps": [], "limits": [], "foods": []},
    }


def week_summary(
    monday: date,
    today: date,
    meals: Sequence[Meal],
    items: Sequence[MealItem],
    profile: Profile,
    tz: ZoneInfo,
    burned: dict[date, int] | None = None,
) -> dict[str, object]:
    done = [m for m in meals if m.status == "done"]
    by_meal: dict[int | None, list[MealItem]] = {}
    for item in items:
        by_meal.setdefault(item.meal_id, []).append(item)
    burned = burned or {}
    counted: list[date] = []
    days = []
    finished: list[dict[str, float]] = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        of_day = [m for m in done if local_day(m.eaten_at, tz) == day]
        totals = nutrients.add([m.nutrients for m in of_day])
        score = _score([i for m in of_day for i in by_meal.get(m.id, [])])
        days.append(
            {
                "date": day.isoformat(),
                "meals": len(of_day),
                "kcal": round(totals["kcal"]),
                "burned": burned.get(day, 0),
                "score": score["value"] if score else None,
            }
        )
        if of_day and day != today:
            finished.append(totals)
            counted.append(day)
    # The average uses finished days with entries. Only when there are none (first day of use) today counts.
    basis = finished or [nutrients.add([m.nutrients for m in done])] if done else []
    average = {k: v / len(basis) for k, v in nutrients.add(basis).items()} if basis else {}
    # Intake and sport are compared over the same days
    extra = round(sum(burned.get(d, 0) for d in counted or [today]) / max(1, len(counted)))
    targets = nutrients.targets(profile, monday, extra)
    table = rows(average, targets)
    rated = sorted((m for m in done if m.score is not None), key=lambda m: m.score or 0)

    def short(m: Meal) -> dict[str, object]:
        return {"id": m.id, "title": m.title, "score": m.score, "has_photo": m.has_photo}

    return {
        "start": monday.isoformat(),
        "end": (monday + timedelta(days=6)).isoformat(),
        "days": days,
        "days_counted": len(basis),
        "meals": len(done),
        "kcal_target": targets["kcal"],
        "burned": sum(burned.values()),
        "score": _score(items),
        "nutrients": table,
        "advice": advice(table, profile.diet) if basis else {"gaps": [], "limits": [], "foods": []},
        "best": short(rated[-1]) if rated else None,
        "worst": short(rated[0]) if len(rated) > 1 else None,
    }
