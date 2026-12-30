import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import { amount, clock, MEAL_TYPES, tone } from "./lib";
import type { Advice, Meal, NutrientRow, Reason } from "./types";

// --- icons ----------------------------------------------------------------------------------------------------

const PATHS = {
  today: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Zm0 4.500a4.500 4.500 0 1 0 0 9 4.500 4.500 0 0 0 0-9Z",
  week: "M5 20V11M12 20V4M19 20v-6",
  history: "M4 6h16M4 12h16M4 18h10",
  profile: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4.500 20.500c1-4 4-5.500 7.500-5.500s6.500 1.500 7.500 5.500",
  camera: "M4 8h3.500L9 5.500h6L16.500 8H20v11H4ZM12 16.500a3.200 3.200 0 1 0 0-6.400 3.200 3.200 0 0 0 0 6.400Z",
  image: "M4 5h16v14H4ZM4 16l4.500-4.500 4 4 2.500-2.500 5 5M15.500 9.500h.01",
  text: "M5 6h14M12 6v13M9 19h6",
  back: "M15 5l-7 7 7 7",
  next: "M9 5l7 7-7 7",
  close: "M6 6l12 12M18 6L6 18",
  star: "M12 3.500l2.600 5.400 5.900.8-4.300 4.100 1 5.900-5.200-2.800-5.200 2.800 1-5.900L3.500 9.700l5.900-.8Z",
  repeat: "M4 12a8 8 0 0 1 13.700-5.700L20 8.500M20 4v4.500h-4.500M20 12a8 8 0 0 1-13.700 5.700L4 15.500M4 20v-4.500h4.500",
  trash: "M5 7h14M10 7V4.500h4V7M7 7l1 12.500h8L17 7",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM16 16l4.500 4.500",
  spark: "M12 3l1.900 6.100L20 11l-6.100 1.900L12 19l-1.900-6.100L4 11l6.100-1.900Z",
  filter: "M4 7h16M7 12h10M10 17h4",
} as const;

export type IconName = keyof typeof PATHS;

export const Icon = ({ name, filled = false }: { name: IconName; filled?: boolean }) => (
  <svg className={filled ? "icon filled" : "icon"} viewBox="0 0 24 24" aria-hidden="true">
    <path d={PATHS[name]} />
  </svg>
);

// --- loading data ---------------------------------------------------------------------------------------------

export interface Loaded<T> {
  data: T | null;
  error: ApiError | null;
  reload: () => void;
  set: (value: T) => void;
}

/** Loads on every change of `key`; answers that arrive too late are ignored. `poll` in ms repeats it. */
export function useLoad<T>(load: () => Promise<T>, key: string, poll?: (data: T) => number | null): Loaded<T> {
  const [state, setState] = useState<{ key: string; data: T | null; error: ApiError | null }>({
    key,
    data: null,
    error: null,
  });
  const [round, setRound] = useState(0);
  const latest = useRef(load);
  latest.current = load;

  useEffect(() => {
    let active = true;
    latest.current().then(
      (data) => active && setState({ key, data, error: null }),
      (error: unknown) => {
        const known = error instanceof ApiError ? error : new ApiError("server", "Unerwarteter Fehler.");
        if (active) setState((s) => ({ key, data: s.key === key ? s.data : null, error: known }));
      },
    );
    return () => {
      active = false;
    };
  }, [key, round]);

  const reload = useCallback(() => setRound((r) => r + 1), []);
  const current = state.key === key;
  const data = current ? state.data : null;
  const wait = data && poll ? poll(data) : null;
  useEffect(() => {
    if (!wait) return;
    const timer = setTimeout(reload, wait);
    return () => clearTimeout(timer);
  }, [wait, reload, state]);

  const set = useCallback((value: T) => setState({ key, data: value, error: null }), [key]);
  return { data, error: current ? state.error : null, reload, set };
}

export const Problem = ({ error, retry }: { error: ApiError; retry: () => void }) => (
  <div className="notice" role="alert">
    <p>{error.message}</p>
    {error.kind === "login" ? (
      <button className="button" onClick={() => location.reload()}>
        Neu anmelden
      </button>
    ) : (
      <button className="button" onClick={retry}>
        Noch einmal laden
      </button>
    )}
  </div>
);

export const Skeleton = ({ lines = 3 }: { lines?: number }) => (
  <div className="skeleton" role="status" aria-label="Lädt">
    {Array.from({ length: lines }, (_, i) => (
      <div key={i} />
    ))}
  </div>
);

// --- pieces ---------------------------------------------------------------------------------------------------

export const ScoreBadge = ({ score, large = false }: { score: number | null; large?: boolean }) => (
  <span
    className={`score ${tone(score)}${large ? " large" : ""}`}
    aria-label={score === null ? "Ohne Bewertung" : `${score} von 100 Punkten`}
  >
    {score ?? "?"}
  </span>
);

export const Section = ({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) => (
  <section className="section">
    <header>
      <h2>{title}</h2>
      {aside}
    </header>
    {children}
  </section>
);

const MACROS = [
  { key: "carbs", factor: 4, name: "Kohlenhydrate" },
  { key: "protein", factor: 4, name: "Eiweiß" },
  { key: "fat", factor: 9, name: "Fett" },
];

/** The plate: the rim fills up with the energy of the day, one colour per macronutrient. */
export function Plate({ values, target }: { values: Record<string, number>; target: number }) {
  const kcal = values.kcal ?? 0;
  const parts = MACROS.map((m) => ({ ...m, energy: (values[m.key] ?? 0) * m.factor }));
  const sum = parts.reduce((a, p) => a + p.energy, 0);
  const filled = target ? Math.min(1, kcal / target) : 0;
  const radius = 88;
  const length = 2 * Math.PI * radius;
  let start = 0;
  const left = Math.round(target - kcal);
  return (
    <figure className="plate">
      <svg viewBox="0 0 220 220" role="img" aria-label={`${Math.round(kcal)} von ${target} Kilokalorien`}>
        <circle className="plate-body" cx="110" cy="110" r="106" />
        <circle className="plate-rim" cx="110" cy="110" r={radius} />
        {parts.map((p) => {
          const share = sum ? (p.energy / sum) * filled : 0;
          const from = start;
          start += share;
          return (
            <circle
              key={p.key}
              className={`arc ${p.key}`}
              cx="110"
              cy="110"
              r={radius}
              strokeDasharray={`${share * length} ${length}`}
              strokeDashoffset={-from * length}
            />
          );
        })}
      </svg>
      <figcaption>
        <strong>{Math.round(kcal).toLocaleString("de-DE")}</strong>
        <span>kcal</span>
        <em>{left >= 0 ? `noch ${left.toLocaleString("de-DE")}` : `${(-left).toLocaleString("de-DE")} darüber`}</em>
      </figcaption>
    </figure>
  );
}

export const MacroLegend = ({ rows }: { rows: NutrientRow[] }) => (
  <ul className="macros">
    {MACROS.map((m) => {
      const row = rows.find((r) => r.key === m.key);
      return (
        row && (
          <li key={m.key} className={m.key}>
            <span>{m.name}</span>
            <strong>{Math.round(row.amount)} g</strong>
            <small>von {Math.round(row.target)} g</small>
          </li>
        )
      );
    })}
  </ul>
);

export const MealCard = ({ meal, open }: { meal: Meal; open: (id: number) => void }) => (
  <button className="meal" onClick={() => open(meal.id)}>
    {meal.has_photo ? (
      <img src={api.photo(meal.id)} alt="" loading="lazy" width="72" height="72" />
    ) : (
      <span className="nophoto" aria-hidden="true">
        {(meal.title || meal.note || "?").slice(0, 1).toUpperCase()}
      </span>
    )}
    <span className="meal-text">
      <strong>
        {meal.status === "pending" ? "Wird analysiert" : meal.title || (meal.note ? meal.note : "Ohne Ergebnis")}
      </strong>
      <small>
        {MEAL_TYPES[meal.meal_type]}, {clock(meal.eaten_at)}
        {meal.status === "done" && `, ${Math.round(meal.nutrients.kcal ?? 0)} kcal`}
      </small>
      {meal.status === "failed" && <small className="failed">{meal.error}</small>}
    </span>
    {meal.status === "pending" ? <span className="spinner" role="status" aria-label="Wird analysiert" /> : null}
    {meal.status === "done" && <ScoreBadge score={meal.score} />}
  </button>
);

const GROUPS = [
  ["macro", "Hauptnährstoffe"],
  ["vitamin", "Vitamine"],
  ["mineral", "Mineralstoffe"],
] as const;

export const NutrientTable = ({ rows, running = false }: { rows: NutrientRow[]; running?: boolean }) => (
  <>
    {GROUPS.map(([group, title]) => (
      <details key={group} className="nutrients" open={group === "macro"}>
        <summary>
          {title}
          <small>{summary(rows.filter((r) => r.group === group), running)}</small>
        </summary>
        <ul>
          {rows
            .filter((r) => r.group === group)
            .map((r) => (
              <li key={r.key} className={`${r.kind} ${running && r.status === "low" ? "open" : r.status}`}>
                <span className="n-label">{r.label}</span>
                <span className="n-value">
                  {amount(r.amount, r.unit)}{" "}
                  <small>
                    {r.kind === "max" ? "max." : "von"} {amount(r.target, r.unit)}
                  </small>
                </span>
                <span className="bar" role="img" aria-label={`${r.percent} Prozent`}>
                  <i style={{ width: `${Math.min(100, r.percent)}%` }} />
                </span>
              </li>
            ))}
        </ul>
      </details>
    ))}
  </>
);

function summary(rows: NutrientRow[], running: boolean): string {
  const low = rows.filter((r) => r.kind === "min" && r.status === "low").length;
  const over = rows.filter((r) => r.kind === "max" && r.status === "over").length;
  const parts = [];
  if (low) parts.push(`${low} ${running ? "offen" : "zu wenig"}`);
  if (over) parts.push(`${over} zu viel`);
  return parts.join(", ") || "alles gut";
}

export function AdviceList({ advice, running = false }: { advice: Advice; running?: boolean }) {
  const [all, setAll] = useState(false);
  const { gaps, limits, foods } = advice;
  if (!gaps.length && !limits.length) return <p className="quiet">Alles im grünen Bereich. Weiter so!</p>;
  const shown = all ? gaps : gaps.slice(0, 4);
  return (
    <div className="advice">
      {foods.length > 0 && (
        <div className="best-foods">
          <p>Damit schließt du mehrere Lücken auf einmal:</p>
          <ul>
            {foods.map((f) => (
              <li key={f.name}>
                <strong>{f.name}</strong>
                <small>{f.covers.slice(0, 3).join(", ")}</small>
              </li>
            ))}
          </ul>
        </div>
      )}
      <ul className="gaps">
        {limits.map((g) => (
          <li key={g.key} className="over">
            <div>
              <strong>{g.label}: zu viel</strong>
              <span>{g.percent} %</span>
            </div>
            <p>{g.note}</p>
          </li>
        ))}
        {shown.map((g) => (
          <li key={g.key} className="low">
            <div>
              <strong>{g.label}: {running ? "noch offen" : "zu wenig"}</strong>
              <span>{g.percent} %</span>
            </div>
            <p>
              {g.foods?.join(", ")}
              {g.note && <small>{g.note}</small>}
            </p>
          </li>
        ))}
      </ul>
      {gaps.length > 4 && (
        <button className="link" onClick={() => setAll(!all)}>
          {all ? "Weniger zeigen" : `Alle ${gaps.length} zeigen`}
        </button>
      )}
    </div>
  );
}

export const Reasons = ({ reasons }: { reasons: Reason[] }) => (
  <ul className="reasons">
    {reasons.map((r) => (
      <li key={r.text} className={r.points > 0 ? "plus" : r.points < 0 ? "minus" : ""}>
        {r.text}
        {r.points !== 0 && <b>{r.points > 0 ? `+${r.points}` : r.points}</b>}
      </li>
    ))}
  </ul>
);

/** Full height panel from the bottom; Escape and the back button close it. */
export function Sheet({ label, close, children }: { label: string; close: () => void; children: ReactNode }) {
  const panel = useRef<HTMLDivElement>(null);
  const latest = useRef(close);
  latest.current = close;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && latest.current();
    document.addEventListener("keydown", onKey);
    document.body.classList.add("locked");
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.classList.remove("locked");
      before?.focus();
    };
  }, []);
  return (
    <div className="sheet" role="dialog" aria-modal="true" aria-label={label} tabIndex={-1} ref={panel}>
      <button className="round close" onClick={close} aria-label="Schließen">
        <Icon name="close" />
      </button>
      {children}
    </div>
  );
}
