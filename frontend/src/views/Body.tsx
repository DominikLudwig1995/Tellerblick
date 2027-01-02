import { useState } from "react";
import { api, type ApiError } from "../api";
import { amount, isoDay, shortDate } from "../lib";
import type { BodyData, Sport } from "../types";
import { Icon, Section, useLoad } from "../ui";

export interface BodyBoxProps {
  day: string;
  sports: Sport[];
  version: number;
  changed: () => void;
  say: (text: string) => void;
}

/** Sport and weight of one day, entered in two taps. */
export function BodyBox({ day, sports, version, changed, say }: BodyBoxProps) {
  const { data } = useLoad(() => api.body(), `body/${version}`);
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState("walk");
  const [minutes, setMinutes] = useState("30");
  const known = data?.weights.find((w) => w.day === day);

  async function act(work: () => Promise<unknown>, done?: string) {
    try {
      await work();
      changed();
      if (done) say(done);
      return true;
    } catch (e) {
      say((e as ApiError).message);
      return false;
    }
  }

  return (
    <Section title="Sport und Gewicht">
      {sports.length > 0 && (
        <ul className="items">
          {sports.map((s) => (
            <li key={s.id}>
              <span>
                <strong>{s.label}</strong>
                <small>
                  {s.minutes} min, {s.id < 0 ? "wartet auf das Netz" : `${s.kcal} kcal zusätzlich`}
                </small>
              </span>
              <button className="round" aria-label={`${s.label} entfernen`} onClick={() => act(() => api.removeSport(s.id))}>
                <Icon name="close" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {adding ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void act(() => api.addSport({ day, kind, minutes: Number(minutes) })).then((ok) => ok && setAdding(false));
          }}
        >
          <div className="fields">
            <label>
              Sportart
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                {data?.kinds.map((k) => (
                  <option key={k.kind} value={k.kind}>
                    {k.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Minuten
              <input
                type="number"
                inputMode="numeric"
                required
                min={1}
                max={1000}
                value={minutes}
                onChange={(e) => setMinutes(e.target.value)}
              />
            </label>
          </div>
          <button className="button primary">Sport eintragen</button>
        </form>
      ) : (
        <div className="body-row">
          <button className="button" onClick={() => setAdding(true)} disabled={!data}>
            Sport eintragen
          </button>
          <WeightField
            key={`${day}/${known?.kg}`}
            known={known?.kg}
            last={data?.current}
            save={(kg) => act(() => api.saveWeight(day, kg), "Gewicht gespeichert.")}
          />
        </div>
      )}
    </Section>
  );
}

function WeightField({ known, last, save }: { known?: number; last?: number; save: (kg: number) => void }) {
  const [text, setText] = useState(known ? amount(known) : "");
  function commit() {
    const kg = Number(text.replace(",", "."));
    if (kg >= 30 && kg <= 350) {
      if (kg !== known) save(kg);
    } else setText(known ? amount(known) : "");
  }
  return (
    <label className="weight-field">
      <input
        inputMode="decimal"
        aria-label="Gewicht in kg"
        placeholder={last ? amount(last) : "Gewicht"}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      />
      kg
    </label>
  );
}

/** Course of the last three months with the goal and the pace. */
export function WeightCard({ version }: { version: number }) {
  const { data } = useLoad(() => api.body(), `body/${version}`);
  if (!data || data.weights.length < 2) return null;
  return (
    <Section title="Gewicht" aside={<strong>{amount(data.current)} kg</strong>}>
      <WeightChart body={data} />
      <p className="quiet-line">{pace(data)}</p>
    </Section>
  );
}

export function pace({ trend, goal, goal_day, current }: BodyData): string {
  if (trend === null) return "Für einen Trend fehlen noch Einträge. Einmal pro Woche wiegen genügt.";
  const speed =
    Math.abs(trend) < 0.05
      ? "Dein Gewicht ist stabil."
      : `${amount(Math.abs(trend))} kg pro Woche ${trend < 0 ? "weniger" : "mehr"}.`;
  if (goal === null) return speed;
  if (Math.abs(goal - current) < 0.5) return `${speed} Du bist an deinem Ziel.`;
  if (goal_day) return `${speed} Etwa am ${shortDate(goal_day)} erreichst du so ${amount(goal)} kg.`;
  return `${speed} Bis zum Ziel von ${amount(goal)} kg fehlen ${amount(Math.abs(goal - current))} kg.`;
}

const WIDTH = 320;
const HEIGHT = 120;

function WeightChart({ body: { weights, goal } }: { body: BodyData }) {
  const time = (day: string) => new Date(day).getTime();
  const first = weights[0]!;
  const last = weights.at(-1)!;
  const values = weights.map((w) => w.kg).concat(goal ?? []);
  // At least two kilograms high: half a kilogram must not look like a landslide
  const middle = (Math.max(...values) + Math.min(...values)) / 2;
  const half = Math.max(1, (Math.max(...values) - Math.min(...values)) / 2) * 1.15;
  const x = (day: string) => 5 + ((time(day) - time(first.day)) / (time(last.day) - time(first.day))) * (WIDTH - 10);
  const y = (kg: number) => HEIGHT / 2 - ((kg - middle) / half) * (HEIGHT / 2 - 6);
  return (
    <figure className="weight">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`Von ${amount(first.kg)} auf ${amount(last.kg)} Kilogramm`}
      >
        {goal !== null && <line className="goal" x1="0" x2={WIDTH} y1={y(goal)} y2={y(goal)} />}
        <polyline points={weights.map((w) => `${x(w.day)},${y(w.kg)}`).join(" ")} />
        <circle cx={x(last.day)} cy={y(last.kg)} r="4.5" />
      </svg>
      <figcaption>
        <span>
          {shortDate(first.day)}, {amount(first.kg)} kg
        </span>
        {goal !== null && <span>Ziel {amount(goal)} kg</span>}
        <span>
          {last.day === isoDay(new Date()) ? "Heute" : shortDate(last.day)}, {amount(last.kg)} kg
        </span>
      </figcaption>
    </figure>
  );
}
