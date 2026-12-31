import { useEffect, useState } from "react";
import { api, type ApiError, type NewMeal } from "../api";
import { localInput, MEAL_TYPES, newId, photoTime, shrink } from "../lib";
import type { MealType } from "../types";
import { Sheet, useLoad } from "../ui";

export interface CaptureProps {
  /** null: describe the meal in words */
  file: File | null;
  close: () => void;
  save: (meal: NewMeal) => Promise<void>;
  repeated: (title: string) => void;
}

export function Capture({ file, close, save, repeated }: CaptureProps) {
  const [preview, setPreview] = useState("");
  const [note, setNote] = useState("");
  const [grams, setGrams] = useState("");
  const [mealType, setMealType] = useState<MealType | "">("");
  const [when, setWhen] = useState(() => photoTime(file?.lastModified ?? Date.now()));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!file) return;
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  async function submit() {
    setBusy(true);
    setError("");
    try {
      const photo = file ? await (await shrink(file)).arrayBuffer() : null;
      const weighed = grams ? `Insgesamt gewogen: ${grams} g` : "";
      const words = [weighed, note.trim()].filter(Boolean).join(". ");
      await save({ clientId: newId(), photo, note: words, eatenAt: when, mealType });
    } catch {
      setError("Das Foto konnte auf dem Handy nicht gespeichert werden. Ist der Speicher voll?");
      setBusy(false);
    }
  }

  // Offline there is nothing to offer, the form works all the same
  const { data: habits } = useLoad(() => api.habits(), "habits");

  async function again(id: number, title: string) {
    setBusy(true);
    try {
      await api.repeat(id);
      repeated(title);
    } catch (e) {
      setError((e as ApiError).message);
      setBusy(false);
    }
  }

  return (
    <Sheet label="Neue Mahlzeit" close={close}>
      {preview && <img className="hero" src={preview} alt="Dein Foto" />}
      <form
        className={file ? "sheet-body" : "sheet-body nohero"}
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <h1>{file ? "Sieht lecker aus" : "Was hast du gegessen?"}</h1>
        {!file && habits && habits.dishes.length > 0 && (
          <div className="often">
            <h2>Oft gegessen</h2>
            <ul>
              {habits.dishes.map((d) => (
                <li key={d.id}>
                  <button type="button" disabled={busy} onClick={() => again(d.id, d.title)}>
                    <strong>{d.title}</strong>
                    <small>
                      {d.grams} g, {d.kcal} kcal
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="fields">
          <label className="wide">
            {file ? "Hinweis (freiwillig)" : "Beschreibung"}
            <textarea
              rows={file ? 2 : 4}
              maxLength={950}
              required={!file}
              placeholder={file ? "Zum Beispiel: mit Hafermilch" : "Zum Beispiel: zwei Scheiben Vollkornbrot mit Käse"}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <label className="wide">
            Gewicht in g (freiwillig)
            <input
              type="number"
              inputMode="numeric"
              min={1}
              max={3000}
              placeholder="Macht es genauer"
              value={grams}
              onChange={(e) => setGrams(e.target.value)}
            />
          </label>
          <label className="wide">
            Wann
            <input
              type="datetime-local"
              value={localInput(when)}
              onChange={(e) => e.target.value && setWhen(new Date(e.target.value).toISOString())}
            />
          </label>
        </div>
        <div className="chips" role="group" aria-label="Art der Mahlzeit">
          {(Object.keys(MEAL_TYPES) as MealType[]).map((t) => (
            <button
              type="button"
              key={t}
              className="chip"
              aria-pressed={mealType === t}
              onClick={() => setMealType(mealType === t ? "" : t)}
            >
              {MEAL_TYPES[t]}
            </button>
          ))}
        </div>
        {error && (
          <p className="failed" role="alert">
            {error}
          </p>
        )}
        <button className="button primary" disabled={busy || (!file && !note.trim())}>
          {busy ? "Speichert" : "Speichern und analysieren"}
        </button>
      </form>
    </Sheet>
  );
}
