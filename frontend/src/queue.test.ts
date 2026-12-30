import { api, ApiError, type NewMeal } from "./api";
import { flush, queue } from "./queue";
import { fail, meal, serve } from "./test/server";

const waiting = (clientId: string, part: Partial<NewMeal> = {}): NewMeal => ({
  clientId, photo: new Uint8Array([1, 2, 3]).buffer, note: "Apfel", eatenAt: "2026-06-01T10:00:00.000Z", mealType: "snack", ...part,
});

afterEach(async () => {
  for (const m of await queue.all()) await queue.remove(m.clientId);
});

test("sends what waits and empties the queue", async () => {
  const server = serve();
  await queue.add(waiting("a"));
  await queue.add(waiting("b", { photo: null, mealType: "" }));
  expect(await flush()).toEqual({ sent: 2, rejected: [], stopped: null });
  expect(await queue.all()).toEqual([]);
  const [first, second] = server.of("POST /meals").map((c) => c.body as FormData);
  expect(first?.get("client_id")).toBe("a");
  expect((first?.get("photo") as File).size).toBe(3);
  expect(first?.get("meal_type")).toBe("snack");
  expect(second?.has("photo")).toBe(false);
  expect(second?.has("meal_type")).toBe(false);
});

test("without a connection the photo stays on the phone", async () => {
  serve({ "POST /meals": new TypeError("offline") });
  await queue.add(waiting("a"));
  const result = await flush();
  expect(result.stopped?.kind).toBe("offline");
  expect(await queue.all()).toHaveLength(1);
  serve();
  expect((await flush()).sent).toBe(1);
});

test.each([[401, "login"], [500, "server"], [429, "server"], [409, "server"]])("status %s keeps the meal", async (status, kind) => {
  serve({ "POST /meals": fail(status) });
  await queue.add(waiting("a"));
  expect((await flush()).stopped?.kind).toBe(kind);
  expect(await queue.all()).toHaveLength(1);
});

test("a refused meal does not block the others", async () => {
  serve({
    "POST /meals": (_, init) =>
      (init.body as FormData).get("client_id") === "a" ? fail(422, "Kein Bild") : meal(),
  });
  await queue.add(waiting("a"));
  await queue.add(waiting("b"));
  expect(await flush()).toEqual({ sent: 1, rejected: ["Kein Bild"], stopped: null });
  expect(await queue.all()).toEqual([]);
});

test("two flushes at the same time send only once", async () => {
  const server = serve();
  await queue.add(waiting("a"));
  await Promise.all([flush(), flush()]);
  expect(server.of("POST /meals")).toHaveLength(1);
});

test("a call during a failing attempt causes another one", async () => {
  let attempts = 0;
  serve({ "POST /meals": () => (++attempts === 1 ? new TypeError("offline") : meal()) });
  await queue.add(waiting("a"));
  const [first, second] = await Promise.all([flush(), flush()]);
  expect(first).toEqual({ sent: 1, rejected: [], stopped: null });
  expect(second).toBe(first);
  expect(attempts).toBe(2);
});

test("an unknown error stops without losing anything", async () => {
  vi.spyOn(api, "create").mockRejectedValue(new Error("?"));
  await queue.add(waiting("a"));
  expect((await flush()).stopped).toBeInstanceOf(ApiError);
  expect(await queue.all()).toHaveLength(1);
});

test("the redirect of a login page is recognized", async () => {
  vi.stubGlobal("fetch", async () => ({ type: "opaqueredirect", status: 0, ok: false }));
  await expect(api.config()).rejects.toMatchObject({ kind: "login" });
});

test("errors without a readable text", async () => {
  serve({ "GET /config": fail(422, [{ msg: "x" }]), "GET /profile": new Response("<html>", { status: 502 }) });
  await expect(api.config()).rejects.toMatchObject({ kind: "rejected", message: "Fehler 422" });
  await expect(api.profile()).rejects.toMatchObject({ kind: "server", message: "Fehler 502" });
});
