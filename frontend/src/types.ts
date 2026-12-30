export type MealType = "breakfast" | "lunch" | "dinner" | "snack";
export type Status = "pending" | "done" | "failed";

export interface Meal {
  id: number;
  client_id: string;
  eaten_at: string;
  meal_type: MealType;
  status: Status;
  error: string;
  title: string;
  note: string;
  summary: string;
  tip: string;
  confidence: number;
  model: string;
  favorite: boolean;
  has_photo: boolean;
  nutrients: Record<string, number>;
  score: number | null;
  grade: string | null;
}

export interface Reason {
  text: string;
  points: number;
}

export interface MealItem {
  id: number;
  name: string;
  grams: number;
  category: string;
  nova: number;
  kcal: number;
}

export interface MealDetail extends Meal {
  items: MealItem[];
  reasons: Reason[];
}

export interface NutrientRow {
  key: string;
  label: string;
  unit: string;
  group: "energy" | "macro" | "vitamin" | "mineral";
  kind: "target" | "min" | "max" | "info";
  amount: number;
  target: number;
  percent: number;
  status: "ok" | "low" | "over";
}

export interface Gap {
  key: string;
  label: string;
  unit: string;
  amount: number;
  target: number;
  percent: number;
  note: string;
  foods?: string[];
}

export interface Advice {
  gaps: Gap[];
  limits: Gap[];
  foods: { name: string; covers: string[] }[];
}

export interface Score {
  value: number;
  grade: string;
  reasons: Reason[];
}

export interface DaySummary {
  date: string;
  running: boolean;
  meals: number;
  pending: number;
  score: Score | null;
  nutrients: NutrientRow[];
  advice: Advice;
  entries: Meal[];
}

export interface ShortMeal {
  id: number;
  title: string;
  score: number;
  has_photo: boolean;
}

export interface WeekSummary {
  start: string;
  end: string;
  days: { date: string; meals: number; kcal: number; score: number | null }[];
  days_counted: number;
  meals: number;
  kcal_target: number;
  score: Score | null;
  nutrients: NutrientRow[];
  advice: Advice;
  best: ShortMeal | null;
  worst: ShortMeal | null;
}

export interface Coach {
  day: string;
  created_at: string;
  intro: string;
  ideas: { title: string; why: string; ingredients: string[]; minutes: number; kcal: number }[];
}

export interface Profile {
  sex: "m" | "f" | "x";
  birth_year: number;
  birth_date: string | null;
  height_cm: number;
  weight_kg: number;
  activity: "low" | "medium" | "high";
  goal: "lose" | "keep" | "gain";
  diet: "omnivore" | "vegetarian" | "vegan";
  avoid: string;
  kcal_target: number | null;
  kcal_calculated: number;
}

export interface Config {
  user: string;
  today: string;
  ai_ready: boolean;
  model: string;
  calls_today: number;
  calls_limit: number;
  cost_month_usd: number;
  has_profile: boolean;
}

export interface Filters {
  q: string;
  from: string;
  to: string;
  meal_type: "" | MealType;
  health: "" | "good" | "middle" | "bad";
  favorite: boolean;
}
