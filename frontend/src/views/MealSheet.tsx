import { useState } from "react";
import { api, type ApiError } from "../api";
import { amount, localInput, MEAL_TYPES } from "../lib";
import type { MealDetail, MealItem, MealType } from "../types";
import { Icon, Problem, Reasons, ScoreBadge, Section, Sheet, Skeleton, useLoad } from "../ui";
import { FoodPicker } from "./FoodPicker";

const FACTS = [
  ["protein", "Eiweiß"],
  ["carbs", "Kohlenhydrate"],
  ["sugar", "Zucker"],
  ["fat", "Fett"],
  ["sat_fat", "Gesättigt"],
  ["fiber", "Ballaststoffe"],
  ["salt", "Salz"],
] as const;

export interface MealSheetProps {
  id: number;
  close: () => void;
  changed: () => void;
  say: (text: string) => void;
}

export function MealSheet({ id, close, changed, say }: MealSheetProps) {
  const { data: meal, error, reload, set } = useLoad(
    () => api.meal(id),
    String(id),
    (m) => (m.status === "pending" ? 1500 : null),
  );
  const [note, setNote] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);

  /** Runs a change, shows the error if there is one and refreshes the lists behind the sheet. */
  async function act(work: () => Promise<unknown>) {
    try {
      await work();
      changed();
    } catch (e) {
      say((e as ApiError).message);
    }
  }

  const patch = (body: Parameters<typeof api.patch>[1]) => act(async () => set(await api.patch(id, body)));

  return (
    <Sheet label="Mahlzeit" close={close}>
      {error && <Problem error={error} retry={reload} />}
      {!meal && !error && <Skeleton lines={5} />}
      {meal && (
        <>
          {meal.has_photo && <img className="hero" src={api.photo(meal.id, "full")} alt={meal.title || "Foto"} />}
          <div className={meal.has_photo ? "sheet-body" : "sheet-body nohero"}>
            <div className="sheet-title">
              <h1>{meal.status === "pending" ? "Wird analysiert" : meal.title || "Ohne Ergebnis"}</h1>
              {meal.status === "done" && <ScoreBadge score={meal.score} large />}
            </div>
            {meal.status === "pending" && (
              <p className="notice small" role="status">
                Die KI schaut sich dein Essen an. Du kannst die App schließen, das Ergebnis wartet hier auf dich.
              </p>
            )}
            {meal.status === "failed" && (
              <p className="notice" role="alert">
                {meal.error}
              </p>
            )}
            {meal.status === "done" && <Result meal={meal} change={act} set={set} />}

            <Section title="Angaben">
              <div className="fields">
                <label className="wide">
                  Wann
                  <input
                    type="datetime-local"
                    key={meal.eaten_at}
                    defaultValue={localInput(meal.eaten_at)}
                    onBlur={(e) => {
                      if (e.target.value && e.target.value !== localInput(meal.eaten_at)) {
                        void patch({ eaten_at: new Date(e.target.value).toISOString() });
                      }
                    }}
                  />
                </label>
                <label className="wide">
                  Art
                  <select value={meal.meal_type} onChange={(e) => patch({ meal_type: e.target.value as MealType })}>
                    {Object.entries(MEAL_TYPES).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="wide">
                  Hinweis für die KI
                  <textarea
                    rows={2}
                    maxLength={1000}
                    placeholder="Zum Beispiel: mit Hafermilch, nur die Hälfte gegessen"
                    value={note ?? meal.note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                </label>
              </div>
              <button
                className="button"
                disabled={meal.status === "pending"}
                onClick={() =>
                  act(async () => {
                    await api.analyze(id, note ?? meal.note);
                    reload();
                  })
                }
              >
                <Icon name="spark" />
                Neu analysieren
              </button>
            </Section>

            <div className="toolbar">
              <button aria-pressed={meal.favorite} onClick={() => patch({ favorite: !meal.favorite })}>
                <Icon name="star" filled={meal.favorite} />
                Favorit
              </button>
              <button
                disabled={meal.status !== "done"}
                onClick={() =>
                  act(async () => {
                    await api.repeat(id);
                    say("Für jetzt noch einmal eingetragen.");
                    close();
                  })
                }
              >
                <Icon name="repeat" />
                Nochmal gegessen
              </button>
              <button className="danger" onClick={() => setAsking(true)}>
                <Icon name="trash" />
                Löschen
              </button>
            </div>
            {asking && (
              <div className="notice" role="alertdialog" aria-label="Löschen bestätigen">
                <p>Mahlzeit mit Foto und Werten endgültig löschen?</p>
                <button
                  className="button danger"
                  onClick={() =>
                    act(async () => {
                      await api.remove(id);
                      close();
                    })
                  }
                >
                  Endgültig löschen
                </button>
                <button className="link" onClick={() => setAsking(false)}>
                  Behalten
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </Sheet>
  );
}

interface ResultProps {
  meal: MealDetail;
  change: (work: () => Promise<unknown>) => Promise<void>;
  set: (meal: MealDetail) => void;
}

function Result({ meal, change, set }: ResultProps) {
  return (
    <>
      <p className="grade">{meal.grade ?? "ohne Bewertung"}</p>
      <p>{meal.summary}</p>
      {meal.tip && (
        <p className="tip">
          <Icon name="spark" />
          <span>{meal.tip}</span>
        </p>
      )}
      <dl className="facts">
        <div className="kcal">
          <dt>Energie</dt>
          <dd>{Math.round(meal.nutrients.kcal ?? 0)} kcal</dd>
        </div>
        {FACTS.map(([key, label]) => (
          <div key={key}>
            <dt>{label}</dt>
            <dd>{amount(meal.nutrients[key] ?? 0, "g")}</dd>
          </div>
        ))}
      </dl>
      <Reasons reasons={meal.reasons} />
      <Section title="Bestandteile" aside={<small>Zum Ändern antippen</small>}>
        <ul className="items">
          {meal.items.map((item) => (
            <Row
              key={`${item.id}/${item.grams}/${item.name}`}
              item={item}
              save={(grams) => change(async () => set(await api.patchItem(meal.id, item.id, { grams })))}
              replace={(food_code) => change(async () => set(await api.patchItem(meal.id, item.id, { food_code })))}
              remove={() => change(async () => set(await api.removeItem(meal.id, item.id)))}
            />
          ))}
        </ul>
        <p className="fine">
          Mengen geschätzt aus {meal.has_photo ? "dem Foto" : "der Beschreibung"}, Sicherheit{" "}
          {Math.round(meal.confidence * 100)} %. Nährwerte je 100 g aus dem Bundeslebensmittelschlüssel, außer bei
          Zutaten mit dem Hinweis „geschätzt“.
        </p>
      </Section>
    </>
  );
}

interface RowProps {
  item: MealItem;
  save: (grams: number) => void;
  replace: (code: string) => void;
  remove: () => void;
}

function Row({ item, save, replace, remove }: RowProps) {
  const [picking, setPicking] = useState(false);
  const [grams, setGrams] = useState(String(item.grams));
  function commit() {
    const value = Number(grams.replace(",", "."));
    if (value > 0 && value <= 3000) {
      if (value !== item.grams) save(value);
    } else setGrams(String(item.grams));
  }
  if (picking) {
    return (
      <li>
        <FoodPicker name={item.name} pick={(food) => replace(food.code)} close={() => setPicking(false)} />
      </li>
    );
  }
  return (
    <li>
      <button className="item-name" onClick={() => setPicking(true)} aria-label={`${item.name} austauschen`}>
        <strong>{item.name}</strong>
        <small>
          {item.kcal} kcal{item.source ? "" : ", geschätzt"}
        </small>
      </button>
      <label>
        <input
          inputMode="decimal"
          aria-label={`Menge ${item.name} in Gramm`}
          value={grams}
          onChange={(e) => setGrams(e.target.value)}
          onFocus={(e) => e.target.select()}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        />
        g
      </label>
      <button className="round" onClick={remove} aria-label={`${item.name} entfernen`}>
        <Icon name="close" />
      </button>
    </li>
  );
}
