import { NO_FILTERS } from "./lib";
import { alreadyThere, type Change, changes, connection, keep, recall, remember } from "./offline";
import type {
  BodyData,
  Coach,
  Config,
  DaySummary,
  Filters,
  FoodHit,
  Habits,
  Meal,
  MealDetail,
  MealType,
  Profile,
  Reminders,
  ReminderTimes,
  Sport,
  WeekSummary,
} from "./types";

export type ErrorKind = "offline" | "login" | "rejected" | "server";

export class ApiError extends Error {
  constructor(
    readonly kind: ErrorKind,
    message: string,
  ) {
    super(message);
  }
}

async function send<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    // A login proxy answers with a redirect to another host; following it would only end in a CORS error.
    response = await fetch(`/api${path}`, { redirect: "manual", ...init });
  } catch {
    connection.set(true);
    throw new ApiError("offline", "Keine Verbindung zum Server.");
  }
  connection.set(false);
  if (response.type === "opaqueredirect" || response.status === 401) {
    throw new ApiError("login", "Bitte neu anmelden.");
  }
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail;
    const message = typeof detail === "string" ? detail : `Fehler ${response.status}`;
    // 4xx: sending the same thing again would not help. 409 and 429 pass with time.
    const final = response.status >= 400 && response.status < 500 && ![403, 408, 409, 429].includes(response.status);
    throw new ApiError(final ? "rejected" : "server", message);
  }
  return body as T;
}

/** Reading: the last answer helps out when there is no connection. */
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const reading = !init.method;
  try {
    const answer = await send<T>(path, init);
    if (reading) await remember(path, answer);
    return answer;
  } catch (error) {
    const stored = reading && (error as ApiError).kind === "offline" ? await recall(path) : undefined;
    if (stored === undefined) throw error;
    return stored as T;
  }
}

/** A change that may wait. Behind others that still wait it gets in line, so the order stays right. */
async function change<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init = body === undefined ? { method } : json(method, body);
  let problem: ApiError;
  try {
    const before = (await waitingChanges()).length ? await sendChanges() : null;
    if (!before?.stopped) return await send<T>(path, init);
    problem = before.stopped;
  } catch (error) {
    problem = error as ApiError;
  }
  const kept = problem.kind === "offline" && (await keep(method, path, body));
  if (!kept) throw problem;
  return kept.answer as T;
}

export const waitingChanges = (): Promise<Change[]> => changes.all().catch(() => []);

export interface Sent {
  sent: number;
  /** What the server refuses for good, with the reason. */
  rejected: string[];
  /** Why sending stopped; the rest keeps waiting. */
  stopped: ApiError | null;
}

let sending: Promise<Sent> | null = null;

async function sendAll(): Promise<Sent> {
  const result: Sent = { sent: 0, rejected: [], stopped: null };
  try {
    if (!(await waitingChanges()).length) return result;
    await request("/config"); // who is logged in now? From here on only the changes of this person count.
    for (let [next] = await waitingChanges(); next; [next] = await waitingChanges()) {
      try {
        if (!(await alreadyThere(next, send))) {
          await send(next.path, next.body === undefined ? { method: next.method } : json(next.method, next.body));
        }
        result.sent += 1;
      } catch (error) {
        if (!(error instanceof ApiError) || error.kind !== "rejected") throw error;
        // Deleted here and elsewhere: that is what was wanted
        if (next.method !== "DELETE") result.rejected.push(`Nicht gespeichert: ${error.message}`);
      }
      await changes.remove(next.n!);
    }
  } catch (error) {
    result.stopped = error instanceof ApiError ? error : new ApiError("server", String(error));
  }
  return result;
}

/** Sends the changes that wait, oldest first. Calls while it runs share the same run. */
export function sendChanges(): Promise<Sent> {
  sending ??= sendAll().finally(() => (sending = null));
  return sending;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const HEALTH = { good: { min_score: "65" }, middle: { min_score: "35", max_score: "64" }, bad: { max_score: "34" } };

export function filterQuery(filters: Filters, offset: number, limit = 30): string {
  const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
  if (filters.q.trim()) params.set("q", filters.q.trim());
  if (filters.from) params.set("from", filters.from);
  if (filters.to) params.set("to", filters.to);
  if (filters.meal_type) params.set("meal_type", filters.meal_type);
  if (filters.favorite) params.set("favorite", "true");
  if (filters.health) for (const [k, v] of Object.entries(HEALTH[filters.health])) params.set(k, v);
  return params.toString();
}

export interface NewMeal {
  clientId: string;
  photo: ArrayBuffer | null;
  note: string;
  eatenAt: string;
  mealType: MealType | "";
}

export const api = {
  config: () => request<Config>("/config"),
  day: (date: string) => request<DaySummary>(`/summary/day?date=${date}`),
  week: (date: string) => request<WeekSummary>(`/summary/week?date=${date}`),
  meals: (filters: Filters, offset: number) =>
    request<{ total: number; meals: Meal[] }>(`/meals?${filterQuery(filters, offset)}`),
  meal: (id: number) => request<MealDetail>(`/meals/${id}`),
  create: (meal: NewMeal) => {
    const form = new FormData();
    form.set("client_id", meal.clientId);
    form.set("note", meal.note);
    form.set("eaten_at", meal.eatenAt);
    if (meal.mealType) form.set("meal_type", meal.mealType);
    if (meal.photo) form.set("photo", new Blob([meal.photo], { type: "image/jpeg" }), "photo.jpg");
    return request<Meal>("/meals", { method: "POST", body: form });
  },
  patch: (id: number, body: Partial<Pick<Meal, "title" | "note" | "meal_type" | "eaten_at" | "favorite">>) =>
    change<MealDetail>("PATCH", `/meals/${id}`, body),
  remove: (id: number) => change<void>("DELETE", `/meals/${id}`),
  analyze: (id: number, note: string) => request<Meal>(`/meals/${id}/analyze`, json("POST", { note })),
  repeat: (id: number) => request<Meal>(`/meals/${id}/repeat`, { method: "POST" }),
  patchItem: (id: number, item: number, body: { grams?: number; food_code?: string }) =>
    request<MealDetail>(`/meals/${id}/items/${item}`, json("PATCH", body)),
  removeItem: (id: number, item: number) =>
    request<MealDetail>(`/meals/${id}/items/${item}`, { method: "DELETE" }),
  foods: (q: string) => request<FoodHit[]>(`/foods?${new URLSearchParams({ q })}`),
  habits: () => request<Habits>("/habits"),
  body: () => request<BodyData>("/body"),
  saveWeight: (day: string, kg: number) => change<void>("PUT", `/weight/${day}`, { kg }),
  addSport: (body: Pick<Sport, "day" | "kind" | "minutes">) => change<Sport>("POST", "/sport", body),
  removeSport: (id: number) => change<void>("DELETE", `/sport/${id}`),
  reminders: () => request<Reminders>("/reminders"),
  saveReminders: (body: ReminderTimes) => request<void>("/reminders", json("PUT", body)),
  addDevice: (body: PushSubscriptionJSON) => request<void>("/reminders/device", json("POST", body)),
  testReminder: () => request<{ sent: number }>("/reminders/test", { method: "POST" }),
  coach: () => request<Coach | null>("/coach"),
  makeCoach: () => request<Coach>("/coach", { method: "POST" }),
  profile: () => request<Profile>("/profile"),
  saveProfile: (body: Omit<Profile, "kcal_calculated">) => change<Profile>("PUT", "/profile", body),
  /** Loads what is likely to be looked at, so it is there without a connection. */
  warm: async (today: string) => {
    await api.config();
    const all = [api.day(today), api.week(today), api.meals(NO_FILTERS, 0), api.profile(), api.body(), api.habits()];
    await Promise.allSettled(all);
  },
  photo: (id: number, size: "thumb" | "full" = "thumb") => `/api/meals/${id}/photo?size=${size}`,
};
