// A small stand-in for the backend: routes by "METHOD /path", records every call.
import type { Advice, BodyData, Config, DaySummary, Meal, MealDetail, NutrientRow, Profile, Reminders, WeekSummary } from "../types";
import { addDays, isoDay } from "../lib";

export const today = isoDay(new Date());

export const meal = (part: Partial<Meal> = {}): Meal => ({
  id: 1,
  client_id: "c1",
  eaten_at: new Date(`${today}T08:15:00`).toISOString(),
  meal_type: "breakfast",
  status: "done",
  error: "",
  title: "Porridge",
  note: "",
  summary: "Warme Haferflocken.",
  tip: "Nimm Nüsse dazu.",
  confidence: 0.8,
  model: "m",
  favorite: false,
  has_photo: true,
  nutrients: { kcal: 420, protein: 15, carbs: 60, fat: 12 },
  score: 82,
  grade: "sehr gesund",
  ...part,
});

export const detail = (part: Partial<MealDetail> = {}): MealDetail => ({
  ...meal(),
  items: [
    { id: 11, name: "Haferflocken", grams: 60, category: "wholegrain", nova: 1, kcal: 222, source: "Hafer Flocken" },
    { id: 12, name: "Milch", grams: 200, category: "dairy", nova: 1, kcal: 130, source: null },
  ],
  reasons: [
    { text: "Viele Ballaststoffe", points: 14 },
    { text: "Viel Zucker", points: -4 },
  ],
  ...part,
});

const row = (part: Partial<NutrientRow>): NutrientRow => ({
  key: "kcal", label: "Energie", unit: "kcal", group: "energy", kind: "target",
  amount: 420, target: 2000, percent: 21, status: "low", ...part,
});

export const rows: NutrientRow[] = [
  row({}),
  row({ key: "protein", label: "Eiweiß", unit: "g", group: "macro", kind: "min", amount: 15, target: 60, percent: 25 }),
  row({ key: "carbs", label: "Kohlenhydrate", unit: "g", group: "macro", kind: "info", amount: 60, target: 250, percent: 24, status: "ok" }),
  row({ key: "fat", label: "Fett", unit: "g", group: "macro", kind: "info", amount: 12, target: 66, percent: 18, status: "ok" }),
  row({ key: "salt", label: "Salz", unit: "g", group: "macro", kind: "max", amount: 9, target: 6, percent: 150, status: "over" }),
  row({ key: "iron", label: "Eisen", unit: "mg", group: "mineral", kind: "min", amount: 12, target: 11, percent: 109, status: "ok" }),
];

const gap = (key: string, label: string) => ({
  key, label, unit: "mg", amount: 1, target: 10, percent: 10, note: "", foods: ["Linsen", "Hirse"],
});

export const advice: Advice = {
  gaps: [gap("a", "Vitamin C"), gap("b", "Kalzium"), gap("c", "Jod"), gap("d", "Zink"), gap("e", "Folat")],
  limits: [{ ...gap("salt", "Salz"), percent: 150, note: "Weniger Fertiggerichte.", foods: undefined }],
  foods: [{ name: "Brokkoli", covers: ["Vitamin C", "Folat"] }],
};

export const day = (part: Partial<DaySummary> = {}): DaySummary => ({
  date: today,
  running: true,
  meals: 1,
  pending: 0,
  score: { value: 82, grade: "sehr gesund", reasons: [{ text: "Kaum Kalorien", points: 0 }] },
  nutrients: rows,
  advice,
  entries: [meal()],
  burned: 0,
  sports: [],
  ...part,
});

export const week = (part: Partial<WeekSummary> = {}): WeekSummary => ({
  start: addDays(today, -6),
  end: today,
  days: Array.from({ length: 7 }, (_, i) => ({
    date: addDays(today, i - 6),
    meals: i > 4 ? 1 : 0,
    kcal: i > 4 ? 1800 : 0,
    burned: 0,
    score: i > 4 ? 70 : null,
  })),
  days_counted: 1,
  meals: 2,
  kcal_target: 2000,
  burned: 350,
  score: { value: 70, grade: "gesund", reasons: [] },
  nutrients: rows,
  advice: { gaps: [], limits: [], foods: [] },
  best: { id: 1, title: "Porridge", score: 82, has_photo: true },
  worst: { id: 2, title: "Pizza", score: 20, has_photo: false },
  ...part,
});

export const profile: Profile = {
  sex: "x", birth_year: 1990, birth_date: null, height_cm: 172, weight_kg: 72, activity: "medium", goal: "keep",
  diet: "omnivore", avoid: "", kcal_target: null, goal_weight_kg: null, kcal_calculated: 2460,
};

export const config: Config = {
  user: "anna", today, ai_ready: true, model: "vendor/model", calls_today: 3, calls_limit: 40,
  cost_month_usd: 0.012, has_profile: true,
};

export const body = (part: Partial<BodyData> = {}): BodyData => ({
  weights: [
    { day: addDays(today, -14), kg: 73 },
    { day: addDays(today, -7), kg: 72.4 },
    { day: today, kg: 72 },
  ],
  current: 72,
  goal: 70,
  trend: -0.5,
  goal_day: addDays(today, 28),
  kinds: [
    { kind: "walk", label: "Spazieren" },
    { kind: "run", label: "Laufen" },
  ],
  ...part,
});

export const reminders: Reminders = { available: true, key: "BKey", devices: 0, meal_time: null, breakfast: null, lunch: null, dinner: null, week: false };

type Answer = Response | Error | object | null;
type Handler = Answer | ((url: URL, init: RequestInit) => Answer);

export interface Call {
  route: string;
  url: URL;
  body: unknown;
}

export function serve(routes: Record<string, Handler> = {}) {
  const calls: Call[] = [];
  const all: Record<string, Handler> = {
    "GET /summary/day": day(),
    "GET /summary/week": week(),
    "GET /meals": { total: 1, meals: [meal()] },
    "GET /meals/1": detail(),
    "GET /coach": null,
    "GET /profile": profile,
    "GET /config": config,
    "GET /body": body(),
    "GET /habits": { portions: [], dishes: [] },
    "GET /reminders": reminders,
    "POST /meals": meal({ status: "pending" }),
    ...routes,
  };
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://localhost");
    const route = `${init.method ?? "GET"} ${url.pathname.replace("/api", "")}`;
    calls.push({ route, url, body: typeof init.body === "string" ? JSON.parse(init.body) : init.body });
    const handler = all[route];
    const answer = typeof handler === "function" ? (handler as (u: URL, i: RequestInit) => Answer)(url, init) : handler;
    if (answer === undefined) throw new Error(`no route ${route}`);
    if (answer instanceof Error) throw answer;
    return answer instanceof Response ? answer.clone() : Response.json(answer);
  });
  return { calls, routes: all, of: (route: string) => calls.filter((c) => c.route === route) };
}

export const fail = (status: number, detail: unknown = "Kaputt") => Response.json({ detail }, { status });
