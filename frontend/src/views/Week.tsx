import { useState } from "react";
import { api } from "../api";
import { addDays, dayLabel, isoDay, shortDate, tone, weekday } from "../lib";
import type { ShortMeal, WeekSummary } from "../types";
import { AdviceList, Icon, NutrientTable, Problem, Reasons, ScoreBadge, Section, Skeleton, useLoad } from "../ui";
import { WeightCard } from "./Body";

export interface WeekProps {
  open: (id: number) => void;
  showDay: (day: string) => void;
  version: number;
}

export function Week({ open, showDay, version }: WeekProps) {
  const today = isoDay(new Date());
  const [day, setDay] = useState(today);
  const { data, error, reload } = useLoad(() => api.week(day), `${day}/${version}`);
  const kcal = data?.nutrients.find((r) => r.key === "kcal");

  return (
    <>
      <header className="top">
        <button className="round" onClick={() => setDay(addDays(day, -7))} aria-label="Woche zurück">
          <Icon name="back" />
        </button>
        <h1>{data ? `${shortDate(data.start)} bis ${shortDate(data.end)}` : "Woche"}</h1>
        <button
          className="round"
          onClick={() => setDay(addDays(day, 7))}
          disabled={!data || data.end >= today}
          aria-label="Woche vor"
        >
          <Icon name="next" />
        </button>
      </header>
      {error && <Problem error={error} retry={reload} />}
      {!data && !error && <Skeleton lines={5} />}
      {data && (
        <>
          <Chart week={data} today={today} showDay={showDay} />
          {data.meals === 0 ? (
            <p className="quiet">In dieser Woche gibt es keine Einträge.</p>
          ) : (
            <>
              <dl className="figures">
                <div>
                  <dt>kcal am Tag</dt>
                  <dd>{Math.round(kcal?.amount ?? 0).toLocaleString("de-DE")}</dd>
                </div>
                <div>
                  <dt>Mahlzeiten</dt>
                  <dd>{data.meals}</dd>
                </div>
                <div>
                  <dt>kcal durch Sport</dt>
                  <dd>{data.burned.toLocaleString("de-DE")}</dd>
                </div>
              </dl>
              {data.score && (
                <Section title="Bewertung der Woche" aside={<ScoreBadge score={data.score.value} large />}>
                  <p className="grade">{data.score.grade}</p>
                  <Reasons reasons={data.score.reasons} />
                  <div className="extremes">
                    <Extreme label="Am gesündesten" meal={data.best} open={open} />
                    <Extreme label="Luft nach oben" meal={data.worst} open={open} />
                  </div>
                </Section>
              )}
              <Section title="Was dir diese Woche fehlt">
                <AdviceList advice={data.advice} />
              </Section>
              <Section title="Durchschnitt pro Tag">
                <NutrientTable rows={data.nutrients} />
                <p className="fine">
                  {data.days_counted === 1 ? "Ein Tag" : `${data.days_counted} Tage`} mit Einträgen gezählt. Sport hebt das
                  Kalorienziel an.
                </p>
              </Section>
            </>
          )}
          <WeightCard version={version} />
        </>
      )}
    </>
  );
}

function Extreme({ label, meal, open }: { label: string; meal: ShortMeal | null; open: (id: number) => void }) {
  if (!meal) return null;
  return (
    <button onClick={() => open(meal.id)}>
      {meal.has_photo && <img src={api.photo(meal.id)} alt="" loading="lazy" />}
      <small>{label}</small>
      <strong>{meal.title}</strong>
    </button>
  );
}

function Chart({ week, today, showDay }: { week: WeekSummary; today: string; showDay: (day: string) => void }) {
  const top = Math.max(week.kcal_target * 1.25, ...week.days.map((d) => d.kcal));
  return (
    <div className="chart">
      <div className="target" style={{ bottom: `${(week.kcal_target / top) * 100}%` }}>
        <span>Ziel {week.kcal_target.toLocaleString("de-DE")}</span>
      </div>
      {week.days.map((d) => (
        <button
          key={d.date}
          disabled={d.date > today}
          onClick={() => showDay(d.date)}
          className={d.date === today ? "now" : ""}
          aria-label={`${dayLabel(d.date, today)}: ${d.kcal} kcal${d.score === null ? "" : `, ${d.score} Punkte`}`}
        >
          <span className="column">
            <i className={tone(d.score)} style={{ height: `${(d.kcal / top) * 100}%` }}>
              {d.score !== null && <b>{d.score}</b>}
            </i>
          </span>
          <small>{weekday(d.date)}</small>
        </button>
      ))}
    </div>
  );
}
