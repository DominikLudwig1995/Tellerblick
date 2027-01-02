// Exchanging foods, dishes that come back, sport, weight and reminders.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import worker from "../public/sw.js?raw";
import { App } from "./App";
import { addDays } from "./lib";
import { body, day, detail, fail, meal, profile, reminders, serve, today } from "./test/server";
import { pace } from "./views/Body";

const user = userEvent.setup();
const start = (hash = "") => {
  location.hash = hash;
  return render(<App />);
};
const button = (name: string | RegExp) => screen.findByRole("button", { name });
const empty = () => new Response(null, { status: 204 });

describe("foods", () => {
  test("shows what is estimated and replaces a wrong ingredient", async () => {
    const found = [{ code: "M1", name: "Haferdrink", kcal: 45 }];
    const server = serve({
      "GET /foods": (url) => (url.searchParams.get("q") === "Hafer" ? found : []),
      "PATCH /meals/1/items/12": detail({ items: [{ ...detail().items[1]!, name: "Haferdrink", source: "Haferdrink" }] }),
    });
    start("#/heute/1");
    expect(await screen.findByText("222 kcal")).toBeInTheDocument();
    expect(screen.getByText("130 kcal, geschätzt")).toBeInTheDocument();
    await user.click(await button("Milch austauschen"));
    const search = screen.getByLabelText("Lebensmittel suchen");
    expect(search).toHaveValue("Milch");
    expect(await screen.findByText("Nichts gefunden.")).toBeInTheDocument();
    await user.click(await button("Abbrechen"));
    await user.click(await button("Milch austauschen"));
    fireEvent.change(screen.getByLabelText("Lebensmittel suchen"), { target: { value: "Hafer" } });
    await user.click(await button(/^Haferdrink/));
    expect(await button("Haferdrink austauschen")).toBeInTheDocument();
    expect(server.of("PATCH /meals/1/items/12")[0]?.body).toEqual({ food_code: "M1" });
  });

  test("a dish that comes back is entered with one tap", async () => {
    const dish = { id: 7, title: "Müsli", count: 5, grams: 280, kcal: 510, has_photo: false };
    const server = serve({
      "GET /habits": { portions: [], dishes: [dish] },
      "POST /meals/7/repeat": fail(500, "Kaputt"),
    });
    start();
    await user.click(await button("Essen beschreiben"));
    await user.click(await button(/^Müsli/));
    expect(await screen.findByText("Kaputt")).toBeInTheDocument();
    server.routes["POST /meals/7/repeat"] = meal({ id: 8 });
    await user.click(await button(/280 g, 510 kcal/));
    expect(await screen.findByText("Müsli ist eingetragen.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  test("the profile lists what was learned", async () => {
    serve({ "GET /habits": { portions: [{ name: "Haferflocken", grams: 80, count: 3 }], dishes: [] } });
    start("#/profil");
    expect(await screen.findByText("meist 80 g")).toBeInTheDocument();
    expect(await screen.findByText(/Max Rubner-Institut/)).toBeInTheDocument();
  });
});

describe("sport and weight", () => {
  test("sport is entered and removed", async () => {
    const run = { id: 3, day: today, kind: "run", label: "Laufen", minutes: 45, kcal: 432 };
    const server = serve({ "POST /sport": fail(422, "Nein"), "DELETE /sport/3": empty() });
    start();
    await waitFor(async () => expect(await button("Sport eintragen")).toBeEnabled());
    await user.click(await button("Sport eintragen"));
    await user.selectOptions(screen.getByLabelText("Sportart"), "Laufen");
    fireEvent.change(screen.getByLabelText("Minuten"), { target: { value: "45" } });
    await user.click(await button("Sport eintragen"));
    expect(await screen.findByText("Nein")).toBeInTheDocument();
    server.routes["POST /sport"] = run;
    server.routes["GET /summary/day"] = day({ burned: 432, sports: [run] });
    await user.click(await button("Sport eintragen"));
    expect(server.of("POST /sport").at(-1)?.body).toEqual({ day: today, kind: "run", minutes: 45 });
    expect(await screen.findByText("45 min, 432 kcal zusätzlich")).toBeInTheDocument();
    expect(screen.getByText(/Durch Sport ist dein Ziel/)).toHaveTextContent("432 kcal");
    server.routes["GET /summary/day"] = day();
    await user.click(await button("Laufen entfernen"));
    await waitFor(() => expect(screen.queryByText(/432/)).not.toBeInTheDocument());
  });

  test("weight of the day", async () => {
    const server = serve({ [`PUT /weight/${today}`]: empty() });
    start();
    await waitFor(() => expect(screen.getByLabelText("Gewicht in kg")).toHaveValue("72"));
    const field = screen.getByLabelText("Gewicht in kg");
    await user.clear(field);
    await user.type(field, "7{Enter}");
    expect(field).toHaveValue("72");
    await user.clear(field);
    await user.type(field, "71,6{Enter}");
    expect(await screen.findByText("Gewicht gespeichert.")).toBeInTheDocument();
    expect(server.of(`PUT /weight/${today}`).map((c) => c.body)).toEqual([{ kg: 71.6 }]);
  });

  test("the week shows the course", async () => {
    serve();
    start("#/woche");
    expect(await screen.findByRole("img", { name: "Von 73 auf 72 Kilogramm" })).toBeInTheDocument();
    expect(screen.getByText("Ziel 70 kg")).toBeInTheDocument();
    expect(screen.getByText("350")).toBeInTheDocument();
  });

  test("no course without entries, and none without a goal line", async () => {
    const server = serve({ "GET /body": body({ weights: [], goal: null, trend: null, goal_day: null }) });
    const { unmount } = start("#/woche");
    await screen.findByText("Bewertung der Woche");
    expect(screen.queryByRole("heading", { name: "Gewicht" })).not.toBeInTheDocument();
    unmount();
    server.routes["GET /body"] = body({
      weights: [{ day: addDays(today, -9), kg: 72 }, { day: addDays(today, -2), kg: 72 }], goal: null, trend: null, goal_day: null,
    });
    start("#/woche");
    expect(await screen.findByText(/fehlen noch Einträge/)).toBeInTheDocument();
    expect(screen.queryByText(/^Ziel \d+ kg/)).not.toBeInTheDocument();
  });

  test.each([
    [{}, /^0,5 kg pro Woche weniger\. Etwa am .+ erreichst du so 70 kg\.$/],
    [{ goal: null }, /^0,5 kg pro Woche weniger\.$/],
    [{ trend: 0.3, goal_day: null }, /^0,3 kg pro Woche mehr\. Bis zum Ziel von 70 kg fehlen 2 kg\.$/],
    [{ trend: 0, goal: 72.2 }, "Dein Gewicht ist stabil. Du bist an deinem Ziel."],
  ])("in words %#", (part, text) => {
    expect(pace(body(part))).toMatch(text);
  });

  test("goal weight in the profile", async () => {
    const server = serve({ "GET /profile": { ...profile, birth_date: "1990-01-01" }, "PUT /profile": profile });
    start("#/profil");
    await user.click(await button("Abnehmen"));
    await user.type(screen.getByLabelText(/Zielgewicht/), "68");
    await user.click(await button("Speichern"));
    await waitFor(() => expect(server.of("PUT /profile")[0]?.body).toMatchObject({ goal_weight_kg: 68 }));
  });
});

describe("reminders", () => {
  const device = { endpoint: "https://fcm.googleapis.com/x", keys: { p256dh: "p", auth: "a" } };
  const subscribe = vi.fn();

  function phone(permission: NotificationPermission) {
    subscribe.mockReset().mockResolvedValue({ toJSON: () => device });
    const pushManager = { getSubscription: async () => null, subscribe };
    vi.stubGlobal("Notification", { requestPermission: async () => permission });
    vi.stubGlobal("PushManager", class {});
    Object.defineProperty(navigator, "serviceWorker", {
      configurable: true,
      value: { ready: Promise.resolve({ pushManager }) },
    });
  }

  afterEach(() => {
    vi.unstubAllGlobals();
    Reflect.deleteProperty(navigator, "serviceWorker");
  });

  test("each meal has its own reminder", async () => {
    phone("granted");
    const server = serve({ "POST /reminders/device": empty(), "PUT /reminders": empty() });
    start("#/profil");
    await user.click(await screen.findByRole("switch", { name: /Mittagessen nicht erfasst/ }));
    const time = await screen.findByLabelText("Erinnern um (Mittagessen)");
    expect(time).toHaveValue("14:00");
    fireEvent.change(time, { target: { value: "13:30" } });
    await waitFor(() => expect(server.of("PUT /reminders").at(-1)?.body).toMatchObject({ lunch: "13:30", dinner: null }));
    await waitFor(() => expect(screen.getByRole("switch", { name: /Mittagessen/ })).toBeEnabled());
    await user.click(screen.getByRole("switch", { name: /Mittagessen/ }));
    await waitFor(() => expect(server.of("PUT /reminders").at(-1)?.body).toMatchObject({ lunch: null }));
  });

  test("switching on registers the phone", async () => {
    phone("granted");
    const server = serve({
      "POST /reminders/device": empty(),
      "PUT /reminders": empty(),
      "POST /reminders/test": { sent: 1 },
    });
    start("#/profil");
    await user.click(await screen.findByRole("switch", { name: /nichts eingetragen/ }));
    const time = await screen.findByLabelText("Uhrzeit");
    expect(time).toHaveValue("13:00");
    expect(subscribe).toHaveBeenCalledWith({ userVisibleOnly: true, applicationServerKey: "BKey" });
    expect(server.of("POST /reminders/device")[0]?.body).toEqual(device);
    fireEvent.change(time, { target: { value: "19:30" } });
    await waitFor(() => expect(screen.getByLabelText("Uhrzeit")).toHaveValue("19:30"));
    await user.click(screen.getByRole("switch", { name: /diese Woche fehlt/ }));
    await waitFor(() => expect(server.of("PUT /reminders").at(-1)?.body).toEqual({ meal_time: "19:30", breakfast: null, lunch: null, dinner: null, week: true }));
    await user.click(await button("Probe senden"));
    expect(await screen.findByText("Die Probe ist unterwegs.")).toBeInTheDocument();
    server.routes["POST /reminders/test"] = { sent: 0 };
    await user.click(await button("Probe senden"));
    expect(await screen.findByText(/Kein Gerät/)).toBeInTheDocument();
    await user.click(screen.getByRole("switch", { name: /nichts eingetragen/ }));
    await waitFor(() => expect(server.of("PUT /reminders").at(-1)?.body).toEqual({ meal_time: null, breakfast: null, lunch: null, dinner: null, week: true }));
  });

  test("a refused permission is explained and nothing is saved", async () => {
    phone("denied");
    const server = serve();
    start("#/profil");
    const toggle = await screen.findByRole("switch", { name: /diese Woche fehlt/ });
    await user.click(toggle);
    expect(await screen.findByText(/sind für diese App gesperrt/)).toBeInTheDocument();
    expect(toggle).not.toBeChecked();
    expect(server.of("PUT /reminders")).toHaveLength(0);
  });

  test("browsers without support say so, a server without reminders shows nothing", async () => {
    const server = serve();
    const { unmount } = start("#/profil");
    expect(await screen.findByText(/kann keine Benachrichtigungen/)).toBeInTheDocument();
    unmount();
    server.routes["GET /reminders"] = { ...reminders, available: false };
    start("#/profil");
    await screen.findByText("KI und Daten");
    expect(screen.queryByRole("heading", { name: "Erinnerungen" })).not.toBeInTheDocument();
  });

  test("on an iPhone the app has to be installed first", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("iPhone");
    serve();
    start("#/profil");
    const card = (await screen.findByRole("heading", { name: "Erinnerungen" })).closest("section")!;
    expect(within(card).getByText(/erst, wenn Tellerblick als App/)).toBeInTheDocument();
  });

  test("the service worker shows the message and opens the app", async () => {
    type Listener = (event: object) => void;
    const listeners: Record<string, Listener> = {};
    const showNotification = vi.fn();
    const clients = { matchAll: vi.fn(async () => [] as object[]), openWindow: vi.fn() };
    const self = {
      addEventListener: (name: string, listener: Listener) => (listeners[name] = listener),
      registration: { showNotification },
      clients,
    };
    new Function("self", "location", worker)(self, { origin: "https://app.test" });
    const run = async (name: string, event: object) => {
      let work: Promise<unknown> = Promise.resolve();
      listeners[name]!({ ...event, waitUntil: (p: Promise<unknown>) => (work = p) });
      await work;
    };
    const message = { title: "Eisen fehlt diese Woche", body: "Linsen", url: "/#/woche", tag: "week" };
    await run("push", { data: { json: () => message } });
    expect(showNotification).toHaveBeenCalledWith(
      "Eisen fehlt diese Woche",
      expect.objectContaining({ body: "Linsen", tag: "week", data: { url: "/#/woche" } }),
    );
    const notification = { close: vi.fn(), data: { url: "/#/woche" } };
    await run("notificationclick", { notification });
    expect(clients.openWindow).toHaveBeenCalledWith("https://app.test/#/woche");
    const open = { navigate: vi.fn(async () => undefined), focus: vi.fn() };
    clients.matchAll.mockResolvedValue([open]);
    await run("notificationclick", { notification });
    expect(open.navigate).toHaveBeenCalledWith("https://app.test/#/woche");
    expect(open.focus).toHaveBeenCalled();
  });
});
