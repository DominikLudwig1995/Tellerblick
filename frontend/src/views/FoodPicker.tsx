import { useState } from "react";
import { api } from "../api";
import type { FoodHit } from "../types";
import { useLoad } from "../ui";

/** Replaces a wrongly recognized ingredient by an entry of the nutrient table. */
export function FoodPicker({ name, pick, close }: { name: string; pick: (food: FoodHit) => void; close: () => void }) {
  const [text, setText] = useState(name);
  const term = text.trim();
  const { data } = useLoad(() => (term.length > 1 ? api.foods(term) : Promise.resolve([])), term);
  return (
    <div className="picker">
      <label>
        Lebensmittel suchen
        <input type="search" autoFocus value={text} onChange={(e) => setText(e.target.value)} onFocus={(e) => e.target.select()} />
      </label>
      <ul>
        {data?.map((food) => (
          <li key={food.code}>
            <button onClick={() => pick(food)}>
              {food.name}
              <small>{food.kcal} kcal je 100 g</small>
            </button>
          </li>
        ))}
      </ul>
      {data && !data.length && term.length > 1 && <p className="quiet-line">Nichts gefunden.</p>}
      <button className="link" onClick={close}>
        Abbrechen
      </button>
    </div>
  );
}
