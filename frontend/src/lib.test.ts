import { filterQuery } from "./api";
import { parseHash } from "./App";
import { addDays, amount, dayLabel, isoDay, localInput, newId, photoTime, shrink, tone } from "./lib";
import { NO_FILTERS } from "./views/History";

test("days cross months and clock changes", () => {
  expect(addDays("2026-03-28", 1)).toBe("2026-03-29");
  expect(addDays("2026-03-29", 1)).toBe("2026-03-30");
  expect(addDays("2026-01-01", -1)).toBe("2025-12-31");
});

test("a day is a local day", () => {
  expect(isoDay(new Date(2026, 0, 5, 0, 5))).toBe("2026-01-05");
  expect(localInput(new Date(2026, 0, 5, 7, 3).toISOString())).toBe("2026-01-05T07:03");
});

test("day names", () => {
  expect(dayLabel("2026-06-03", "2026-06-03")).toBe("Heute");
  expect(dayLabel("2026-06-02", "2026-06-03")).toBe("Gestern");
  expect(dayLabel("2026-06-01", "2026-06-03")).toBe("Montag, 1. Juni");
});

test("amounts are short", () => {
  expect(amount(1234.5, "mg")).toBe("1.235 mg");
  expect(amount(12.345)).toBe("12,3");
  expect(amount(0.256, "g")).toBe("0,26 g");
});

test.each([[95, "great"], [65, "good"], [50, "middle"], [35, "poor"], [0, "bad"], [null, "none"]])("tone of %s", (score, name) => {
  expect(tone(score)).toBe(name);
});

test("time of a picture from the gallery", () => {
  const now = Date.parse("2026-06-10T12:00:00Z");
  expect(photoTime(Date.parse("2026-06-09T18:00:00Z"), now)).toBe("2026-06-09T18:00:00.000Z");
  expect(photoTime(Date.parse("2020-01-01T00:00:00Z"), now)).toBe("2026-06-10T12:00:00.000Z");
  expect(photoTime(now + 5000, now)).toBe("2026-06-10T12:00:00.000Z");
});

test("ids are unique", () => {
  expect(newId()).toMatch(/^[0-9a-f]{32}$/);
  expect(newId()).not.toBe(newId());
});

describe("shrink", () => {
  const file = new Blob(["original"]);

  test("reduces the longest edge", async () => {
    vi.stubGlobal("createImageBitmap", async () => ({ width: 4000, height: 3000, close: () => undefined }));
    let size: number[] = [];
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (this: HTMLCanvasElement, done) {
      size = [this.width, this.height];
      done(new Blob(["small"]));
    });
    expect((await shrink(file)).size).toBe(5);
    expect(size).toEqual([1600, 1200]);
  });

  test("keeps the original when the browser cannot read it", async () => {
    vi.stubGlobal("createImageBitmap", () => Promise.reject(new Error("HEIC")));
    expect(await shrink(file)).toBe(file);
  });
});

test("filters become a query", () => {
  expect(filterQuery(NO_FILTERS, 0)).toBe("offset=0&limit=30");
  const query = new URLSearchParams(
    filterQuery({ q: " Reis & Ei ", from: "2026-01-01", to: "2026-01-31", meal_type: "lunch", health: "middle", favorite: true }, 30),
  );
  expect(Object.fromEntries(query)).toEqual({
    offset: "30", limit: "30", q: "Reis & Ei", from: "2026-01-01", to: "2026-01-31",
    meal_type: "lunch", min_score: "35", max_score: "64", favorite: "true",
  });
});

test.each([
  ["", "heute", ""],
  ["#/woche", "woche", ""],
  ["#/verlauf/12", "verlauf", "12"],
  ["#/neu", "heute", "neu"],
  ["#/quatsch", "heute", ""],
])("route %s", (hash, tab, sheet) => {
  expect(parseHash(hash)).toEqual({ tab, sheet });
});
