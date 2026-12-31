import { useEffect, useState } from "react";
import { api, type ApiError, type NewMeal } from "../api";
import { addDays, dayLabel, isoDay } from "../lib";
import type { Coach } from "../types";
import {
  AdviceList,
  Icon,
  MacroLegend,
  MealCard,
  NutrientTable,
  Plate,
  Problem,
  Reasons,
  ScoreBadge,
  Section,
  Skeleton,
  useLoad,
} from "../ui";
import { BodyBox } from "./Body";

export interface TodayProps {
  day: string;
  setDay: (day: string) => void;
  open: (id: number) => void;
  waiting: NewMeal[];
  version: number;
  pickPhoto: () => void;
  describe: () => void;
  changed: () => void;
  say: (text: string) => void;
}

export function Today({ day, setDay, open, waiting, version, pickPhoto, describe, changed, say }: TodayProps) {
  const today = isoDay(new Date());
  const { data, error, reload } = useLoad(() => api.day(day), `${day}/${version}`, (d) => (d.pending ? 2000 : null));
  // Keeps the last numbers on the screen while the next ones load.
  const [shown, setShown] = useState(data);
  useEffect(() => {
    if (data) setShown(data);
  }, [data]);
  const view = data ?? (shown?.date === day ? shown : null);
  const values = Object.fromEntries((view?.nutrients ?? []).map((r) => [r.key, r.amount]));
  const target = view?.nutrients.find((r) => r.key === "kcal")?.target ?? 0;

  return (
    <>
      <header className="top">
        <button className="round" onClick={() => setDay(addDays(day, -1))} aria-label="Tag zurück">
          <Icon name="back" />
        </button>
        <h1>{dayLabel(day, today)}</h1>
        <button
          className="round"
          onClick={() => setDay(addDays(day, 1))}
          disabled={day >= today}
          aria-label="Tag vor"
        >
          <Icon name="next" />
        </button>
      </header>
      {error && <Problem error={error} retry={reload} />}
      {!view && !error && <Skeleton lines={4} />}
      {view && (
        <>
          <Plate values={values} target={target} />
          <MacroLegend rows={view.nutrients} />
          {view.burned > 0 && (
            <p className="burned">
              Durch Sport ist dein Ziel um <strong>{view.burned.toLocaleString("de-DE")} kcal</strong> höher.
            </p>
          )}
        </>
      )}

      <Section
        title="Gegessen"
        aside={
          <span className="actions">
            <button className="round" onClick={pickPhoto} aria-label="Foto aus der Galerie">
              <Icon name="image" />
            </button>
            <button className="round" onClick={describe} aria-label="Essen beschreiben">
              <Icon name="text" />
            </button>
          </span>
        }
      >
        {waiting.length > 0 && (
          <p className="notice small" role="status">
            {waiting.length === 1 ? "Eine Mahlzeit wartet" : `${waiting.length} Mahlzeiten warten`} auf die Verbindung
            und {waiting.length === 1 ? "wird" : "werden"} automatisch gesendet.
          </p>
        )}
        {view?.entries.map((m) => (
          <MealCard key={m.id} meal={m} open={open} />
        ))}
        {view && !view.entries.length && !waiting.length && (
          <p className="quiet">
            Noch nichts eingetragen. Tippe unten auf die Kamera und fotografiere, was du isst.
          </p>
        )}
      </Section>

      {view && <BodyBox key={day} {...{ day, version, changed, say }} sports={view.sports} />}

      {view?.score && (
        <Section title="So gesund war es" aside={<ScoreBadge score={view.score.value} large />}>
          <p className="grade">{view.score.grade}</p>
          <Reasons reasons={view.score.reasons} />
        </Section>
      )}
      {view && view.meals > 0 && (
        <>
          <Section title={view.running ? "Was heute noch fehlt" : "Was gefehlt hat"}>
            <AdviceList advice={view.advice} running={view.running} />
          </Section>
          {view.running && <CoachBox />}
          <Section title="Alle Nährwerte">
            <NutrientTable rows={view.nutrients} running={view.running} />
          </Section>
        </>
      )}
    </>
  );
}

export function CoachBox() {
  const stored = useLoad(() => api.coach(), "coach");
  const [fresh, setFresh] = useState<Coach | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const plan = fresh ?? stored.data;

  async function ask() {
    setBusy(true);
    setError("");
    try {
      setFresh(await api.makeCoach());
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title="Was esse ich als Nächstes?">
      {plan && <p>{plan.intro}</p>}
      {plan?.ideas.map((idea) => (
        <details key={idea.title} className="idea">
          <summary>
            <strong>{idea.title}</strong>
            <small>
              {idea.minutes} min, {idea.kcal} kcal
            </small>
          </summary>
          <p>{idea.why}</p>
          <ul>
            {idea.ingredients.map((i) => (
              <li key={i}>{i}</li>
            ))}
          </ul>
        </details>
      ))}
      {error && (
        <p className="failed" role="alert">
          {error}
        </p>
      )}
      <button className="button" onClick={ask} disabled={busy}>
        <Icon name="spark" />
        {busy ? "Einen Moment" : plan ? "Neue Ideen" : "Drei Ideen holen"}
      </button>
    </Section>
  );
}
