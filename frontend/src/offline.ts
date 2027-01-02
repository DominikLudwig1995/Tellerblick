// Without a connection the last answers of the server are shown, and simple changes wait until it is back.
// Everything belongs to one login: another person on the same phone never sees or sends it.
import { run } from "./store";
import type { BodyData, Config, DaySummary, Meal, MealDetail, Profile, Sport } from "./types";

export interface Change {
  n?: number;
  user: string;
  method: string;
  path: string;
  body?: unknown;
  /** Temporary id of a sport entry that the server does not know yet. */
  temp?: number;
  /** Entries that were there before: what else looks the same is this one, sent but not answered. */
  known?: number[];
}

const USER = "tellerblick.user";
const PHOTOS = "tellerblick-photos";
const NEVER = /^\/(foods|reminders)/;
const day = (path: string) => /^\/summary\/day\?date=(.+)$/.exec(path)?.[1];
const user = () => localStorage.getItem(USER) ?? "";

// --- is there a connection? -----------------------------------------------------------------------------------

let offline = false;
const listeners = new Set<() => void>();
export const connection = {
  offline: () => offline,
  set(value: boolean) {
    if (offline === value) return;
    offline = value;
    listeners.forEach((listener) => listener());
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
};

// --- answers --------------------------------------------------------------------------------------------------

const read = <T>(path: string) => run<T | undefined>("answers", "readonly", (s) => s.get(path));
const write = (path: string, value: unknown) => run("answers", "readwrite", (s) => s.put(value, path));
const paths = () => run("answers", "readonly", (s) => s.getAllKeys()) as Promise<string[]>;

export async function remember(path: string, value: unknown): Promise<void> {
  if (NEVER.test(path)) return;
  try {
    if (path === "/config" && (value as Config).user !== user()) {
      await run("answers", "readwrite", (s) => s.clear());
      await globalThis.caches?.delete(PHOTOS);
      localStorage.setItem(USER, (value as Config).user);
    }
    await write(path, value);
  } catch {
    // private mode without a database: then there is nothing to show later
  }
}

/** A day that was never loaded: the frame of another day without its values. */
function emptyDay(from: DaySummary, date: string): DaySummary {
  const nutrients = from.nutrients.map((row) => ({ ...row, amount: 0, percent: 0, status: "ok" as const }));
  const advice = { gaps: [], limits: [], foods: [] };
  const nothing = { meals: 0, pending: 0, score: null, entries: [], burned: 0, sports: [] };
  return { ...from, ...nothing, date, running: true, nutrients, advice };
}

/** What the app shows without a connection, undefined: nothing known. */
export async function recall(path: string): Promise<unknown> {
  try {
    const answer = await read(path);
    if (answer !== undefined) return answer;
    const all = await paths();
    const date = day(path);
    if (date) {
      const other = all.filter((p) => day(p)).sort().at(-1);
      return other && emptyDay((await read<DaySummary>(other))!, date);
    }
    const id = /^\/meals\/(\d+)$/.exec(path)?.[1];
    for (const list of id ? all.filter((p) => day(p) || p.startsWith("/meals?")) : []) {
      const { entries, meals } = (await read<{ entries?: Meal[]; meals: Meal[] }>(list))!;
      const meal = (entries ?? meals).find((m) => m.id === Number(id));
      if (meal) return { ...meal, items: [], reasons: [] };
    }
  } catch {
    // as above
  }
  return undefined;
}

async function edit<T>(fits: (path: string) => boolean, change: (value: T, path: string) => T): Promise<void> {
  for (const path of (await paths()).filter(fits)) await write(path, change((await read<T>(path))!, path));
}

type Lists = { entries?: Meal[]; meals: Meal[] | number; total?: number };
/** Changes a meal in all stored lists; null takes it out. */
const editMeals = (id: number, change: (meal: Meal) => Meal | null) =>
  edit<Lists>(
    (p) => Boolean(day(p)) || p.startsWith("/meals?"),
    (value) => {
      const apply = (list: Meal[]) => list.map((m) => (m.id === id ? change(m) : m)).filter((m) => m !== null);
      if (value.entries) return { ...value, entries: apply(value.entries) };
      const meals = apply(value.meals as Meal[]);
      return { ...value, meals, total: value.total! - (value.meals as Meal[]).length + meals.length };
    },
  );

// --- changes --------------------------------------------------------------------------------------------------

export const changes = {
  add: (change: Change) => run("changes", "readwrite", (s) => s.add(change)),
  remove: (n: number) => run("changes", "readwrite", (s) => s.delete(n)),
  /** Only those of the person who is logged in. */
  all: async () => (await run<Change[]>("changes", "readonly", (s) => s.getAll())).filter((c) => c.user === user()),
};

/** Keeps a change for later and shows it at once. Returns false if it needs the server. */
export async function keep(method: string, path: string, body?: unknown): Promise<{ answer: unknown } | false> {
  const change: Change = { user: user(), method, path, body };
  const [, kind, key, more] = path.split("/");
  const id = Number(key);
  let answer: unknown;

  if (kind === "meals" && !more && method === "PATCH") {
    const meal = (await recall(path)) as MealDetail | undefined;
    if (!meal) return false;
    answer = { ...meal, ...(body as Partial<Meal>) };
    await write(path, answer);
    await editMeals(id, (m) => ({ ...m, ...(body as Partial<Meal>) }));
  } else if (kind === "meals" && !more && method === "DELETE") {
    await run("answers", "readwrite", (s) => s.delete(path));
    await editMeals(id, () => null);
  } else if (kind === "weight") {
    const { kg } = body as { kg: number };
    await edit<BodyData>(
      (p) => p === "/body",
      (data) => {
        const weights = [...data.weights.filter((w) => w.day !== key), { day: key!, kg }];
        weights.sort((a, b) => a.day.localeCompare(b.day));
        return { ...data, weights, current: weights.at(-1)!.kg };
      },
    );
  } else if (kind === "sport" && method === "POST") {
    const sport = body as Pick<Sport, "day" | "kind" | "minutes">;
    const label = ((await read<BodyData>("/body"))?.kinds ?? []).find((k) => k.kind === sport.kind)?.label;
    const place = `/summary/day?date=${sport.day}`;
    const shown = (await recall(place)) as DaySummary | undefined;
    change.temp = -Date.now();
    change.known = shown?.sports.map((s) => s.id) ?? [];
    answer = { ...sport, id: change.temp, label: label ?? "Sport", kcal: 0 } satisfies Sport;
    if (shown) await write(place, { ...shown, sports: [...shown.sports, answer as Sport] });
  } else if (kind === "sport" && method === "DELETE") {
    await edit<DaySummary>(
      (p) => Boolean(day(p)),
      (data) => ({ ...data, sports: data.sports.filter((s) => s.id !== id) }),
    );
    const waiting = (await changes.all()).find((c) => c.temp === id);
    if (waiting) {
      await changes.remove(waiting.n!);
      return { answer };
    }
  } else if (path === "/profile") {
    const before = await read<Profile>("/profile");
    if (!before) return false;
    answer = { ...before, ...(body as Partial<Profile>) };
    await write(path, answer);
  } else return false;

  await changes.add(change);
  return { answer };
}

/** Was this sport entry saved although the answer got lost? */
export async function alreadyThere(change: Change, load: (path: string) => Promise<unknown>): Promise<boolean> {
  if (!change.known) return false;
  const { day: date, kind, minutes } = change.body as Sport;
  const { sports } = (await load(`/summary/day?date=${date}`)) as DaySummary;
  return sports.some((s) => !change.known!.includes(s.id) && s.kind === kind && s.minutes === minutes);
}
