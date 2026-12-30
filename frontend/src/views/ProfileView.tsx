import { useEffect, useState } from "react";
import { api, type ApiError } from "../api";
import type { Profile } from "../types";
import { InstallCard } from "../install";
import { Problem, Section, Skeleton, useLoad } from "../ui";

const SEX = { f: "Frau", m: "Mann", x: "Divers" };
const ACTIVITY = { low: "Meist sitzend", medium: "Etwas Bewegung", high: "Sehr aktiv" };
const GOAL = { lose: "Abnehmen", keep: "Halten", gain: "Zunehmen" };
const DIET = { omnivore: "Mischkost", vegetarian: "Vegetarisch", vegan: "Vegan" };

type Form = Omit<Profile, "kcal_calculated">;

export function ProfileView({ say, changed }: { say: (text: string) => void; changed: () => void }) {
  const profile = useLoad(() => api.profile(), "profile");
  const config = useLoad(() => api.config(), "config");
  const [form, setForm] = useState<Form | null>(null);
  useEffect(() => {
    if (profile.data) {
      const { kcal_calculated: _, ...rest } = profile.data;
      setForm(rest);
    }
  }, [profile.data]);

  const change = (part: Partial<Form>) => setForm((f) => f && { ...f, ...part });

  function choice<K extends "sex" | "activity" | "goal" | "diet">(name: K, label: string, options: Record<string, string>) {
    return (
      <fieldset>
        <legend>{label}</legend>
        <div className="segments">
          {Object.entries(options).map(([value, text]) => (
            <button
              type="button"
              key={value}
              aria-pressed={form?.[name] === value}
              onClick={() => change({ [name]: value } as Partial<Form>)}
            >
              {text}
            </button>
          ))}
        </div>
      </fieldset>
    );
  }

  const number = (name: "height_cm" | "weight_kg", label: string, min: number, max: number, step = 1) => (
    <label>
      {label}
      <input
        type="number"
        inputMode="decimal"
        required
        {...{ min, max, step }}
        value={form?.[name] || ""}
        onChange={(e) => change({ [name]: e.target.valueAsNumber || 0 })}
      />
    </label>
  );

  async function save() {
    if (!form) return;
    try {
      profile.set(await api.saveProfile(form));
      config.reload();
      changed();
      say("Gespeichert. Deine Ziele sind neu berechnet.");
    } catch (e) {
      say((e as ApiError).message);
    }
  }

  return (
    <>
      <header className="top plain">
        <h1>Profil</h1>
        {config.data && config.data.user !== "default" && <span className="count name">{config.data.user}</span>}
      </header>
      {profile.error && <Problem error={profile.error} retry={profile.reload} />}
      {!form && !profile.error && <Skeleton lines={6} />}
      {form && (
        <form
          className="profile"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          <p className="notice small">
            Dein Tagesziel: <strong>{profile.data?.kcal_calculated.toLocaleString("de-DE")} kcal</strong>. Körperdaten
            bleiben auf diesem Server und gehen nicht an die KI.
          </p>
          {choice("sex", "Geschlecht", SEX)}
          <div className="fields">
            <label className="wide">
              Geburtstag
              <input
                type="date"
                required
                min="1900-01-01"
                max="2020-12-31"
                value={form.birth_date ?? ""}
                onChange={(e) => change({ birth_date: e.target.value || null })}
              />
            </label>
            {number("height_cm", "Größe (cm)", 100, 250)}
            {number("weight_kg", "Gewicht (kg)", 30, 350, 0.1)}
          </div>
          {choice("activity", "Alltag", ACTIVITY)}
          {choice("goal", "Ziel", GOAL)}
          {choice("diet", "Ernährung", DIET)}
          <div className="fields">
            <label className="wide">
              Unverträglichkeiten und was du nicht magst
              <input
                maxLength={300}
                placeholder="Zum Beispiel: Laktose, Pilze"
                value={form.avoid}
                onChange={(e) => change({ avoid: e.target.value })}
              />
            </label>
            <label className="wide">
              Eigenes Kalorienziel (freiwillig)
              <input
                type="number"
                inputMode="numeric"
                min={1200}
                max={6000}
                placeholder="Wird sonst berechnet"
                value={form.kcal_target ?? ""}
                onChange={(e) => change({ kcal_target: e.target.valueAsNumber || null })}
              />
            </label>
          </div>
          <button className="button primary">Speichern</button>
        </form>
      )}
      <InstallCard />
      {config.data && (
        <Section title="KI und Daten">
          {!config.data.ai_ready && (
            <p className="notice" role="alert">
              Es ist kein OpenRouter-Schlüssel eingerichtet. Fotos werden gespeichert, aber nicht analysiert.
            </p>
          )}
          <dl className="plain-list">
            <div>
              <dt>Modell</dt>
              <dd>{config.data.model}</dd>
            </div>
            <div>
              <dt>Anfragen heute</dt>
              <dd>
                {config.data.calls_today} von {config.data.calls_limit}
              </dd>
            </div>
            <div>
              <dt>Kosten im Monat</dt>
              <dd>{config.data.cost_month_usd.toLocaleString("de-DE", { maximumFractionDigits: 3 })} USD</dd>
            </div>
          </dl>
          <a className="button" href="/api/export.csv" download>
            Alles als CSV herunterladen
          </a>
          <p className="fine">
            Werte aus Fotos sind Schätzungen und ersetzen keine Ernährungsberatung oder ärztlichen Rat. Die Zielwerte
            orientieren sich an den D-A-CH-Referenzwerten für gesunde Erwachsene.
          </p>
        </Section>
      )}
    </>
  );
}
