import { useEffect, useState } from "react";
import { api, type ApiError } from "../api";
import { addDays, dayLabel, isoDay, MEAL_TYPES } from "../lib";
import type { Filters, Meal } from "../types";
import { Icon, MealCard, Problem, Skeleton, useLoad } from "../ui";

export const NO_FILTERS: Filters = { q: "", from: "", to: "", meal_type: "", health: "", favorite: false };

const HEALTH = [
  ["good", "Gesund"],
  ["middle", "Mittel"],
  ["bad", "Ungesund"],
] as const;

export function History({ open, version }: { open: (id: number) => void; version: number }) {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [typed, setTyped] = useState("");
  const [more, setMore] = useState<Meal[]>([]);
  const [dates, setDates] = useState(false);
  const [problem, setProblem] = useState("");
  const key = `${JSON.stringify(filters)}/${version}`;
  const { data, error, reload } = useLoad(() => api.meals(filters, 0), key);

  useEffect(() => {
    const timer = setTimeout(() => setFilters((f) => (f.q === typed ? f : { ...f, q: typed })), 300);
    return () => clearTimeout(timer);
  }, [typed]);
  useEffect(() => setMore([]), [data]);

  const meals = [...(data?.meals ?? []), ...more];
  const change = (part: Partial<Filters>) => setFilters((f) => ({ ...f, ...part }));
  const active = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);
  const today = isoDay(new Date());

  async function loadMore() {
    setProblem("");
    try {
      const page = await api.meals(filters, meals.length);
      setMore((m) => [...m, ...page.meals]);
    } catch (e) {
      setProblem((e as ApiError).message);
    }
  }

  const chip = (label: string, on: boolean, click: () => void) => (
    <button key={label} className="chip" aria-pressed={on} onClick={click}>
      {label}
    </button>
  );

  let last = "";
  return (
    <>
      <header className="top plain">
        <h1>Verlauf</h1>
        {data && <span className="count">{data.total}</span>}
      </header>
      <div className="filters">
        <label className="search">
          <Icon name="search" />
          <input
            type="search"
            placeholder="Gericht oder Zutat"
            aria-label="Suche"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
        </label>
        <div className="chips">
          {chip("Favoriten", filters.favorite, () => change({ favorite: !filters.favorite }))}
          {HEALTH.map(([value, label]) =>
            chip(label, filters.health === value, () => change({ health: filters.health === value ? "" : value })),
          )}
          {(Object.keys(MEAL_TYPES) as (keyof typeof MEAL_TYPES)[]).map((t) =>
            chip(MEAL_TYPES[t], filters.meal_type === t, () => change({ meal_type: filters.meal_type === t ? "" : t })),
          )}
          {chip("7 Tage", filters.from === addDays(today, -6) && !filters.to, () =>
            change({ from: filters.from === addDays(today, -6) ? "" : addDays(today, -6), to: "" }),
          )}
          {chip("Zeitraum", dates, () => setDates(!dates))}
        </div>
        {dates && (
          <div className="range">
            <label>
              Von
              <input type="date" value={filters.from} max={today} onChange={(e) => change({ from: e.target.value })} />
            </label>
            <label>
              Bis
              <input type="date" value={filters.to} max={today} onChange={(e) => change({ to: e.target.value })} />
            </label>
          </div>
        )}
        {active && (
          <button
            className="link"
            onClick={() => {
              setFilters(NO_FILTERS);
              setTyped("");
            }}
          >
            Filter zurücksetzen
          </button>
        )}
      </div>
      {error && <Problem error={error} retry={reload} />}
      {!data && !error && <Skeleton lines={5} />}
      {data && !meals.length && (
        <p className="quiet">{active ? "Nichts passt zu diesen Filtern." : "Hier erscheinen deine Mahlzeiten."}</p>
      )}
      <div className="list">
        {meals.map((m) => {
          const day = isoDay(new Date(m.eaten_at));
          const heading = day !== last;
          last = day;
          return (
            <div key={m.id}>
              {heading && <h2 className="day">{dayLabel(day, today)}</h2>}
              <MealCard meal={m} open={open} />
            </div>
          );
        })}
      </div>
      {problem && (
        <p className="failed" role="alert">
          {problem}
        </p>
      )}
      {data && meals.length < data.total && (
        <button className="button" onClick={loadMore}>
          Mehr laden
        </button>
      )}
    </>
  );
}
