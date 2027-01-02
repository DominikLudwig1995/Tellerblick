import type { Filters, MealType } from "./types";

export const MEAL_TYPES: Record<MealType, string> = {
  breakfast: "Frühstück",
  lunch: "Mittagessen",
  dinner: "Abendessen",
  snack: "Snack",
};

const pad = (n: number) => String(n).padStart(2, "0");

/** Local calendar day as YYYY-MM-DD (toISOString would give the UTC day). */
export const isoDay = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

// Noon: adding days never slips over a clock change.
export const parseDay = (day: string) => new Date(`${day}T12:00:00`);

export function addDays(day: string, days: number): string {
  const d = parseDay(day);
  d.setDate(d.getDate() + days);
  return isoDay(d);
}

export function dayLabel(day: string, today = isoDay(new Date())): string {
  if (day === today) return "Heute";
  if (day === addDays(today, -1)) return "Gestern";
  return parseDay(day).toLocaleDateString("de-DE", { weekday: "long", day: "numeric", month: "long" });
}

export const weekday = (day: string) => parseDay(day).toLocaleDateString("de-DE", { weekday: "short" }).slice(0, 2);

export const shortDate = (day: string) =>
  parseDay(day).toLocaleDateString("de-DE", { day: "numeric", month: "short" });

export const clock = (iso: string) =>
  new Date(iso).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });

/** Value for <input type="datetime-local">. */
export function localInput(iso: string): string {
  const d = new Date(iso);
  return `${isoDay(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function amount(value: number, unit = ""): string {
  const digits = value >= 100 ? 0 : value >= 10 ? 1 : 2;
  const text = value.toLocaleString("de-DE", { maximumFractionDigits: digits });
  return unit ? `${text} ${unit}` : text;
}

export type Tone = "great" | "good" | "middle" | "poor" | "bad" | "none";

export function tone(score: number | null | undefined): Tone {
  if (score === null || score === undefined) return "none";
  if (score >= 80) return "great";
  if (score >= 65) return "good";
  if (score >= 50) return "middle";
  return score >= 35 ? "poor" : "bad";
}

const WEEK = 7 * 24 * 3600 * 1000;

/** A picture from the gallery was taken earlier: its date is the better guess, if it is plausible. */
export function photoTime(lastModified: number, now = Date.now()): string {
  const plausible = lastModified > now - WEEK && lastModified <= now;
  return new Date(plausible ? lastModified : now).toISOString();
}

export const MAX_EDGE = 1600;

/** Makes the picture small before the upload: 200 kB instead of 5 MB, and no position data. */
export async function shrink(file: Blob): Promise<Blob> {
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const factor = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * factor);
    canvas.height = Math.round(bitmap.height * factor);
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
    return blob ?? file;
  } catch {
    return file; // the server shrinks it as well
  }
}

export function newId(): string {
  // randomUUID needs https; over plain http in a home network it does not exist
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export const NO_FILTERS: Filters = { q: "", from: "", to: "", meal_type: "", health: "", favorite: false };
