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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    // A login proxy answers with a redirect to another host; following it would only end in a CORS error.
    response = await fetch(`/api${path}`, { redirect: "manual", ...init });
  } catch {
    throw new ApiError("offline", "Keine Verbindung zum Server.");
  }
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
    request<MealDetail>(`/meals/${id}`, json("PATCH", body)),
  remove: (id: number) => request<void>(`/meals/${id}`, { method: "DELETE" }),
  analyze: (id: number, note: string) => request<Meal>(`/meals/${id}/analyze`, json("POST", { note })),
  repeat: (id: number) => request<Meal>(`/meals/${id}/repeat`, { method: "POST" }),
  patchItem: (id: number, item: number, body: { grams?: number; food_code?: string }) =>
    request<MealDetail>(`/meals/${id}/items/${item}`, json("PATCH", body)),
  removeItem: (id: number, item: number) =>
    request<MealDetail>(`/meals/${id}/items/${item}`, { method: "DELETE" }),
  foods: (q: string) => request<FoodHit[]>(`/foods?${new URLSearchParams({ q })}`),
  habits: () => request<Habits>("/habits"),
  body: () => request<BodyData>("/body"),
  saveWeight: (day: string, kg: number) => request<void>(`/weight/${day}`, json("PUT", { kg })),
  addSport: (body: Pick<Sport, "day" | "kind" | "minutes">) => request<Sport>("/sport", json("POST", body)),
  removeSport: (id: number) => request<void>(`/sport/${id}`, { method: "DELETE" }),
  reminders: () => request<Reminders>("/reminders"),
  saveReminders: (body: Pick<Reminders, "meal_time" | "week">) => request<void>("/reminders", json("PUT", body)),
  addDevice: (body: PushSubscriptionJSON) => request<void>("/reminders/device", json("POST", body)),
  testReminder: () => request<{ sent: number }>("/reminders/test", { method: "POST" }),
  coach: () => request<Coach | null>("/coach"),
  makeCoach: () => request<Coach>("/coach", { method: "POST" }),
  profile: () => request<Profile>("/profile"),
  saveProfile: (body: Omit<Profile, "kcal_calculated">) => request<Profile>("/profile", json("PUT", body)),
  photo: (id: number, size: "thumb" | "full" = "thumb") => `/api/meals/${id}/photo?size=${size}`,
};
