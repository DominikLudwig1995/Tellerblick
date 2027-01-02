// Without a connection: the last answers are shown, changes wait and are sent later.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api, sendChanges, waitingChanges } from "./api";
import { App } from "./App";
import { addDays, NO_FILTERS } from "./lib";
import { body, config, day, detail, fail, meal, profile, serve, today } from "./test/server";

const gone = new TypeError("Failed to fetch");
const user = userEvent.setup();
const ALL = [
  "GET /summary/day", "GET /summary/week", "GET /meals", "GET /meals/1", "GET /coach", "GET /profile", "GET /config",
  "GET /body", "GET /habits", "GET /reminders", "GET /foods", "PATCH /meals/1", "DELETE /meals/1", "PUT /profile",
  `PUT /weight/${today}`, "POST /sport", "DELETE /sport/7", "POST /meals/1/analyze",
];
/** Everything was looked at once, then the server is away. */
async function away() {
  serve({ "GET /summary/day": day({ entries: [meal()], meals: 1 }) });
  await api.warm(today);
  return serve(Object.fromEntries(ALL.map((route) => [route, gone])));
}
const empty = () => new Response(null, { status: 204 });

test("the last answers are still there, others are an error", async () => {
  await away();
  expect((await api.day(today)).entries).toHaveLength(1);
  expect((await api.profile()).height_cm).toBe(profile.height_cm);
  await expect(api.foods("Hafer")).rejects.toMatchObject({ kind: "offline" });
  // never opened, but known from the list
  expect(await api.meal(1)).toMatchObject({ id: 1, items: [] });
  await expect(api.meal(99)).rejects.toMatchObject({ kind: "offline" });
});

test("a day that was never loaded is an empty day", async () => {
  await away();
  const tomorrow = await api.day(addDays(today, 1));
  expect(tomorrow).toMatchObject({ date: addDays(today, 1), meals: 0, entries: [], score: null });
  expect(tomorrow.nutrients.every((n) => n.amount === 0)).toBe(true);
});

test("errors of the server are not hidden behind old answers", async () => {
  await away();
  serve({ "GET /profile": fail(500) });
  await expect(api.profile()).rejects.toMatchObject({ kind: "server" });
});

test("changes are shown at once and sent in order", async () => {
  await away();
  await api.patch(1, { title: "Brot", favorite: true });
  await api.saveWeight(today, 69.5);
  await api.saveProfile({ ...profile, height_cm: 181 });
  expect((await api.day(today)).entries[0]).toMatchObject({ title: "Brot", favorite: true });
  expect((await api.meals(NO_FILTERS, 0)).meals[0]?.title).toBe("Brot");
  expect((await api.meal(1)).title).toBe("Brot");
  expect((await api.body()).weights.at(-1)).toEqual({ day: today, kg: 69.5 });
  expect((await api.profile()).height_cm).toBe(181);
  expect(await waitingChanges()).toHaveLength(3);

  const server = serve({ "PATCH /meals/1": detail(), [`PUT /weight/${today}`]: empty(), "PUT /profile": profile });
  expect(await sendChanges()).toEqual({ sent: 3, rejected: [], stopped: null });
  const sent = server.calls.filter((c) => !c.route.startsWith("GET")).map((c) => c.route);
  expect(sent).toEqual(["PATCH /meals/1", `PUT /weight/${today}`, "PUT /profile"]);
  expect(await waitingChanges()).toEqual([]);
});

test("a deleted meal is gone everywhere", async () => {
  await away();
  await api.remove(1);
  expect((await api.day(today)).entries).toEqual([]);
  expect(await api.meals(NO_FILTERS, 0)).toEqual({ total: 0, meals: [] });
  // deleted on another device as well: nothing to complain about
  serve({ "DELETE /meals/1": fail(404) });
  expect(await sendChanges()).toMatchObject({ rejected: [], stopped: null });
  expect(await waitingChanges()).toEqual([]);
});

test("sport can be entered and taken back before the server knows it", async () => {
  await away();
  const entry = await api.addSport({ day: today, kind: "walk", minutes: 30 });
  expect(entry.id).toBeLessThan(0);
  expect((await api.day(today)).sports.at(-1)).toMatchObject({ kind: "walk", minutes: 30 });
  await api.removeSport(entry.id);
  expect(await waitingChanges()).toEqual([]);
  await api.removeSport(7);
  expect(await waitingChanges()).toHaveLength(1);
});

test("sport whose answer got lost is not entered twice", async () => {
  await away();
  await api.addSport({ day: today, kind: "walk", minutes: 30 });
  const there = { id: 70, day: today, kind: "walk", label: "Gehen", minutes: 30, kcal: 90 };
  const server = serve({ "GET /summary/day": day({ sports: [there] }) });
  expect((await sendChanges()).stopped).toBeNull();
  expect(server.of("POST /sport")).toHaveLength(0);
  expect(await waitingChanges()).toEqual([]);
});

test("what needs the server says so", async () => {
  await away();
  await expect(api.analyze(1, "")).rejects.toMatchObject({ kind: "offline" });
  await expect(api.patch(99, { title: "x" })).rejects.toMatchObject({ kind: "offline" });
  expect(await waitingChanges()).toEqual([]);
});

test("a refused change is reported and does not block the next", async () => {
  await away();
  await api.patch(1, { title: "Brot" });
  await api.saveWeight(today, 70);
  serve({ "PATCH /meals/1": fail(404, "Mahlzeit nicht gefunden"), [`PUT /weight/${today}`]: empty() });
  expect(await sendChanges()).toEqual({
    sent: 1, rejected: ["Nicht gespeichert: Mahlzeit nicht gefunden"], stopped: null,
  });
});

test("a new change waits behind those that wait", async () => {
  await away();
  await api.patch(1, { title: "alt" });
  const server = serve({ "PATCH /meals/1": detail() });
  await api.patch(1, { title: "neu" });
  expect(server.of("PATCH /meals/1").map((c) => c.body)).toEqual([{ title: "alt" }, { title: "neu" }]);
});

test("another person neither sees nor sends anything", async () => {
  await away();
  await api.saveWeight(today, 70);
  const server = serve({ "GET /config": { ...config, user: "bob" }, [`PUT /weight/${today}`]: empty() });
  expect(await sendChanges()).toMatchObject({ sent: 0, stopped: null });
  expect(server.of(`PUT /weight/${today}`)).toHaveLength(0);
  serve({ "GET /body": gone });
  await expect(api.body()).rejects.toMatchObject({ kind: "offline" });
  // back with the first login: now it is sent
  const again = serve({ [`PUT /weight/${today}`]: empty() });
  await api.config();
  expect(await sendChanges()).toMatchObject({ sent: 1 });
  expect(again.of(`PUT /weight/${today}`)).toHaveLength(1);
});

test("the app says that it is offline and how much waits", async () => {
  await away();
  location.hash = "#/heute/1";
  render(<App />);
  expect(await screen.findByText(/Offline, gespeicherter Stand/)).toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: /Favorit|merken/i }));
  expect(await screen.findByText(/1 Änderung wartet auf das Netz/)).toBeInTheDocument();
  const server = serve({ "PATCH /meals/1": detail({ favorite: true }) });
  dispatchEvent(new Event("online"));
  await waitFor(() => expect(server.of("PATCH /meals/1")).toHaveLength(1));
  await waitFor(() => expect(screen.queryByText(/Offline, gespeicherter/)).not.toBeInTheDocument());
  void body;
});
