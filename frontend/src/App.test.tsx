import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { addDays, isoDay } from "./lib";
import { queue } from "./queue";
import { advice, config, day, detail, fail, meal, profile, serve, today, week } from "./test/server";

const user = userEvent.setup();
const start = (hash = "") => {
  location.hash = hash;
  return render(<App />);
};
const button = (name: string | RegExp) => screen.findByRole("button", { name });
const heading = (name: string | RegExp) => screen.findByRole("heading", { name });

afterEach(async () => {
  for (const m of await queue.all()) await queue.remove(m.clientId);
});

describe("today", () => {
  test("shows plate, meals, score and what is missing", async () => {
    serve();
    start();
    expect(await screen.findByRole("img", { name: "420 von 2000 Kilokalorien" })).toBeInTheDocument();
    expect(screen.getByText("noch 1.580")).toBeInTheDocument();
    expect(screen.getByText("Porridge")).toBeInTheDocument();
    expect(screen.getAllByLabelText("82 von 100 Punkten")).toHaveLength(2);
    expect(screen.getByText("Vitamin C: noch offen")).toBeInTheDocument();
    expect(screen.getByText("Salz: zu viel")).toBeInTheDocument();
    expect(screen.queryByText("Folat: noch offen")).not.toBeInTheDocument();
    await user.click(await button("Alle 5 zeigen"));
    expect(screen.getByText("Folat: noch offen")).toBeInTheDocument();
    expect(screen.getByText("1 offen, 1 zu viel")).toBeInTheDocument();
  });

  test("goes back a day, but never into the future", async () => {
    const server = serve({
      "GET /summary/day": (url) => day({ date: url.searchParams.get("date") ?? "", running: false, entries: [], meals: 0, score: null }),
    });
    start();
    expect(await button("Tag vor")).toBeDisabled();
    await user.click(await button("Tag zurück"));
    await heading("Gestern");
    await waitFor(() => expect(server.of("GET /summary/day").at(-1)?.url.search).toBe(`?date=${addDays(today, -1)}`));
    expect(await screen.findByText(/Noch nichts eingetragen/)).toBeInTheDocument();
    expect(await button("Tag vor")).toBeEnabled();
  });

  test("more than the target", async () => {
    const rows = day().nutrients.map((r) => (r.key === "kcal" ? { ...r, amount: 2300 } : r));
    serve({ "GET /summary/day": day({ nutrients: rows, running: false, advice: { gaps: [], limits: [], foods: [] } }) });
    start();
    expect(await screen.findByText("300 darüber")).toBeInTheDocument();
    expect(screen.getByText(/Alles im grünen Bereich/)).toBeInTheDocument();
  });

  test("polls until the analysis is done", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = serve({ "GET /summary/day": day({ pending: 1, entries: [meal({ status: "pending", title: "" })] }) });
    start();
    expect(await screen.findByText("Wird analysiert")).toBeInTheDocument();
    server.routes["GET /summary/day"] = day();
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText("Porridge")).toBeInTheDocument();
    vi.useRealTimers();
  });

  test("failed meals say why", async () => {
    serve({ "GET /summary/day": day({ entries: [meal({ status: "failed", title: "", note: "", has_photo: false, error: "Kein Essen" })] }) });
    start();
    expect(await screen.findByText("Kein Essen")).toBeInTheDocument();
    expect(screen.getByText("Ohne Ergebnis")).toBeInTheDocument();
  });

  test("an error can be retried", async () => {
    const server = serve({ "GET /summary/day": new TypeError("offline") });
    start();
    expect(await screen.findByText("Keine Verbindung zum Server.")).toBeInTheDocument();
    server.routes["GET /summary/day"] = day();
    await user.click(await button("Noch einmal laden"));
    expect(await screen.findByText("Porridge")).toBeInTheDocument();
  });

  test("an expired login offers to sign in again", async () => {
    serve({ "GET /summary/day": fail(401) });
    start();
    expect(await button("Neu anmelden")).toBeInTheDocument();
  });

  test("refreshes when the app comes back", async () => {
    const server = serve();
    start();
    await screen.findByText("Porridge");
    const before = server.of("GET /summary/day").length;
    fireEvent(document, new Event("visibilitychange"));
    await waitFor(() => expect(server.of("GET /summary/day").length).toBeGreaterThan(before));
  });
});

describe("coach", () => {
  const plan = {
    day: today, created_at: "", intro: "Fast geschafft.",
    ideas: [{ title: "Linsensalat", why: "Eisen", ingredients: ["100 g Linsen"], minutes: 20, kcal: 400 }],
  };

  test("gets ideas on request", async () => {
    const server = serve({ "POST /coach": plan });
    start();
    await user.click(await button("Drei Ideen holen"));
    expect(await screen.findByText("Linsensalat")).toBeInTheDocument();
    expect(await button("Neue Ideen")).toBeInTheDocument();
    server.routes["POST /coach"] = fail(429, "Tageslimit erreicht");
    await user.click(await button("Neue Ideen"));
    expect(await screen.findByText("Tageslimit erreicht")).toBeInTheDocument();
    expect(screen.getByText("Linsensalat")).toBeInTheDocument();
  });

  test("shows the stored plan of the day", async () => {
    serve({ "GET /coach": plan });
    start();
    expect(await screen.findByText("Fast geschafft.")).toBeInTheDocument();
  });
});

describe("new meal", () => {
  const photo = () => new File(["jpeg"], "essen.jpg", { type: "image/jpeg", lastModified: Date.now() - 1000 });

  test("from the camera to the server", async () => {
    const server = serve();
    start();
    await user.upload(await screen.findByTestId("camera"), photo());
    const sheet = await screen.findByRole("dialog", { name: "Neue Mahlzeit" });
    expect(within(sheet).getByAltText("Dein Foto")).toHaveAttribute("src", "blob:preview");
    await user.type(within(sheet).getByLabelText(/Hinweis/), "mit Hafermilch");
    await user.type(within(sheet).getByLabelText(/Gewicht/), "320");
    await user.click(within(sheet).getByRole("button", { name: "Snack" }));
    await user.click(within(sheet).getByRole("button", { name: "Speichern und analysieren" }));
    await waitFor(() => expect(server.of("POST /meals")).toHaveLength(1));
    const body = server.of("POST /meals")[0]?.body as FormData;
    expect(body.get("note")).toBe("Insgesamt gewogen: 320 g. mit Hafermilch");
    expect(body.get("meal_type")).toBe("snack");
    expect((body.get("photo") as File).size).toBe(4);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await queue.all()).toEqual([]);
  });

  test("without a connection it waits and is sent later", async () => {
    const server = serve({ "POST /meals": new TypeError("offline") });
    start();
    await user.upload(await screen.findByTestId("gallery"), photo());
    await user.click(await button("Speichern und analysieren"));
    expect(await screen.findByText(/Eine Mahlzeit wartet/)).toBeInTheDocument();
    server.routes["POST /meals"] = meal();
    fireEvent(window, new Event("online"));
    await waitFor(() => expect(screen.queryByText(/Eine Mahlzeit wartet/)).not.toBeInTheDocument());
  });

  test("keeps trying while something waits", async () => {
    const server = serve({ "POST /meals": new TypeError("offline") });
    start();
    await user.upload(await screen.findByTestId("camera"), photo());
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setInterval", "clearInterval"] });
    await user.click(await button("Speichern und analysieren"));
    expect(await screen.findByText(/Eine Mahlzeit wartet/)).toBeInTheDocument();
    server.routes["POST /meals"] = meal();
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    vi.useRealTimers();
    await waitFor(() => expect(screen.queryByText(/Eine Mahlzeit wartet/)).not.toBeInTheDocument());
  });

  test("described in words", async () => {
    const server = serve({ "POST /meals": fail(422, "Zu kurz") });
    start();
    await user.click(await button("Essen beschreiben"));
    const save = await button("Speichern und analysieren");
    expect(save).toBeDisabled();
    await user.type(screen.getByLabelText("Beschreibung"), "Käsebrot");
    fireEvent.change(screen.getByLabelText("Wann"), { target: { value: `${addDays(today, -1)}T19:00` } });
    await user.click(save);
    expect(await screen.findByText("Zu kurz")).toBeInTheDocument();
    const body = server.of("POST /meals")[0]?.body as FormData;
    expect(isoDay(new Date(String(body.get("eaten_at"))))).toBe(addDays(today, -1));
    await heading("Gestern"); // the day of the meal, not today
  });

  test("a full phone is reported", async () => {
    serve();
    vi.spyOn(queue, "add").mockRejectedValue(new Error("QuotaExceeded"));
    start("#/neu");
    await user.type(await screen.findByLabelText("Beschreibung"), "Apfel");
    await user.click(await button("Speichern und analysieren"));
    expect(await screen.findByText(/Speicher voll/)).toBeInTheDocument();
  });

  test("an expired login keeps the photo", async () => {
    serve({ "POST /meals": fail(401) });
    start();
    await user.upload(await screen.findByTestId("camera"), photo());
    await user.click(await button("Speichern und analysieren"));
    expect(await screen.findByText(/dann wird dein Foto gesendet/)).toBeInTheDocument();
    expect(await queue.all()).toHaveLength(1);
  });
});

describe("one meal", () => {
  test("opens from the list and closes with escape and back", async () => {
    serve();
    start();
    await user.click((await screen.findByText("Porridge")).closest("button")!);
    expect(await screen.findByText("Nimm Nüsse dazu.")).toBeInTheDocument();
    expect(location.hash).toBe("#/heute/1");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  test("corrects an amount", async () => {
    const changed = detail({ items: [{ ...detail().items[0]!, grams: 90, kcal: 333 }] });
    const server = serve({ "PATCH /meals/1/items/11": changed, "DELETE /meals/1/items/11": detail({ items: [] }) });
    start("#/heute/1");
    const input = await screen.findByLabelText("Menge Haferflocken in Gramm");
    await user.clear(input);
    await user.type(input, "90,5{Enter}");
    expect(await screen.findByText("333 kcal")).toBeInTheDocument();
    expect(server.of("PATCH /meals/1/items/11")[0]?.body).toEqual({ grams: 90.5 });
    await user.click(await button("Haferflocken entfernen"));
    await waitFor(() => expect(screen.queryByText("Haferflocken")).not.toBeInTheDocument());
  });

  test("nonsense amounts are put back", async () => {
    const server = serve();
    start("#/heute/1");
    const input = await screen.findByLabelText("Menge Milch in Gramm");
    await user.clear(input);
    await user.type(input, "viel{Enter}");
    expect(input).toHaveValue("200");
    expect(server.calls.some((c) => c.route.startsWith("PATCH"))).toBe(false);
  });

  test("favourite, type and time", async () => {
    const server = serve({ "PATCH /meals/1": (_, init) => detail(JSON.parse(String(init.body)) as object) });
    start("#/heute/1");
    await user.click(await button("Favorit"));
    await waitFor(() => expect(screen.getByRole("button", { name: "Favorit" })).toHaveAttribute("aria-pressed", "true"));
    await user.selectOptions(screen.getByLabelText("Art"), "dinner");
    fireEvent.blur(screen.getByLabelText("Wann"), { target: { value: `${today}T00:10` } });
    await waitFor(() => expect(server.of("PATCH /meals/1")).toHaveLength(3));
    expect(server.of("PATCH /meals/1").map((c) => c.body)).toEqual([
      { favorite: true },
      { meal_type: "dinner" },
      { eaten_at: new Date(`${today}T00:10`).toISOString() },
    ]);
  });

  test("a failed analysis starts again with a hint", async () => {
    const server = serve({
      "GET /meals/1": detail({ status: "failed", error: "Kein Essen", title: "", items: [], score: null, has_photo: false }),
      "POST /meals/1/analyze": meal({ status: "pending" }),
    });
    start("#/heute/1");
    expect(await screen.findByText("Kein Essen")).toBeInTheDocument();
    expect(await button("Nochmal gegessen")).toBeDisabled();
    await user.type(screen.getByLabelText("Hinweis für die KI"), "Tofu");
    server.routes["GET /meals/1"] = detail({ status: "pending", title: "" });
    await user.click(await button("Neu analysieren"));
    expect(server.of("POST /meals/1/analyze")[0]?.body).toEqual({ note: "Tofu" });
    expect(await screen.findByText(/Die KI schaut sich/)).toBeInTheDocument();
  });

  test("eaten again", async () => {
    serve({ "POST /meals/1/repeat": meal({ id: 2 }) });
    start("#/heute/1");
    await user.click(await button("Nochmal gegessen"));
    const toast = await screen.findByText("Für jetzt noch einmal eingetragen.");
    await user.click(toast);
    expect(toast).not.toBeInTheDocument();
  });

  test("deleting asks first", async () => {
    const server = serve({ "DELETE /meals/1": new Response(null, { status: 204 }) });
    start("#/heute/1");
    await user.click(await button("Löschen"));
    await user.click(await button("Behalten"));
    expect(server.of("DELETE /meals/1")).toHaveLength(0);
    await user.click(await button("Löschen"));
    await user.click(await button("Endgültig löschen"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(server.of("DELETE /meals/1")).toHaveLength(1);
  });

  test("errors appear as a message", async () => {
    serve({ "PATCH /meals/1": fail(500, "Datenbank weg") });
    start("#/heute/1");
    await user.click(await button("Favorit"));
    expect(await screen.findByText("Datenbank weg")).toBeInTheDocument();
  });

  test("a meal that is gone", async () => {
    serve({ "GET /meals/1": fail(404, "Diese Mahlzeit gibt es nicht.") });
    start("#/heute/1");
    expect(await screen.findByText("Diese Mahlzeit gibt es nicht.")).toBeInTheDocument();
    await user.click(await button("Schließen"));
    await waitFor(() => expect(location.hash).toBe("#/heute"));
  });
});

describe("week", () => {
  test("shows the days and leads to one of them", async () => {
    const server = serve();
    start("#/woche");
    expect(await screen.findByText("Bewertung der Woche")).toBeInTheDocument();
    expect(screen.getByText("Am gesündesten")).toBeInTheDocument();
    await user.click(await button(/^Gestern: 1800 kcal, 70 Punkte/));
    await heading("Gestern");
    expect(server.of("GET /summary/day").at(-1)?.url.searchParams.get("date")).toBe(addDays(today, -1));
  });

  test("opens the best meal and pages back", async () => {
    const server = serve({ "GET /summary/week": (url) => (url.searchParams.get("date") === today ? week() : week({ meals: 0, best: null, worst: null, end: addDays(today, -7) })) });
    start("#/woche");
    await user.click((await screen.findByText("Am gesündesten")).closest("button")!);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await user.click(await button("Schließen"));
    await user.click(await button("Woche zurück"));
    expect(await screen.findByText(/keine Einträge/)).toBeInTheDocument();
    await user.click(await button("Woche vor"));
    expect(await screen.findByText("Bewertung der Woche")).toBeInTheDocument();
    expect(server.of("GET /summary/week").length).toBeGreaterThanOrEqual(3);
  });

  test("error", async () => {
    serve({ "GET /summary/week": fail(500) });
    start("#/woche");
    expect(await screen.findByText("Kaputt")).toBeInTheDocument();
  });
});

describe("history", () => {
  test("filters on the server", async () => {
    const server = serve();
    start("#/verlauf");
    await screen.findByText("Porridge");
    const last = () => Object.fromEntries(server.of("GET /meals").at(-1)!.url.searchParams);
    await user.click(await button("Gesund"));
    await user.click(await button("Favoriten"));
    await user.click(await button("Frühstück"));
    await user.click(await button("7 Tage"));
    await waitFor(() =>
      expect(last()).toMatchObject({ min_score: "65", favorite: "true", meal_type: "breakfast", from: addDays(today, -6) }),
    );
    await user.type(screen.getByLabelText("Suche"), "Hafer");
    await waitFor(() => expect(last().q).toBe("Hafer"));
    await user.click(await button("Zeitraum"));
    fireEvent.change(screen.getByLabelText("Bis"), { target: { value: today } });
    fireEvent.change(screen.getByLabelText("Von"), { target: { value: "2026-01-01" } });
    await waitFor(() => expect(last()).toMatchObject({ from: "2026-01-01", to: today }));
    await user.click(await button("Filter zurücksetzen"));
    await waitFor(() => expect(last()).toEqual({ offset: "0", limit: "30" }));
    expect(screen.getByLabelText("Suche")).toHaveValue("");
  });

  test("loads more", async () => {
    const server = serve({
      "GET /meals": (url) =>
        url.searchParams.get("offset") === "0"
          ? { total: 2, meals: [meal()] }
          : { total: 2, meals: [meal({ id: 2, title: "Pizza", eaten_at: "2026-01-05T12:00:00Z" })] },
    });
    start("#/verlauf");
    await user.click(await button("Mehr laden"));
    expect(await screen.findByText("Pizza")).toBeInTheDocument();
    expect(await heading("Montag, 5. Januar")).toBeInTheDocument();
    expect(server.of("GET /meals").at(-1)?.url.searchParams.get("offset")).toBe("1");
    expect(screen.queryByRole("button", { name: "Mehr laden" })).not.toBeInTheDocument();
  });

  test("a failing next page is reported", async () => {
    const server = serve({ "GET /meals": { total: 9, meals: [meal()] } });
    start("#/verlauf");
    const more = await button("Mehr laden");
    server.routes["GET /meals"] = fail(500, "Kaputt");
    await user.click(more);
    expect(await screen.findByText("Kaputt")).toBeInTheDocument();
  });

  test("nothing found", async () => {
    serve({ "GET /meals": { total: 0, meals: [] } });
    start("#/verlauf");
    expect(await screen.findByText("Hier erscheinen deine Mahlzeiten.")).toBeInTheDocument();
    await user.click(await button("Ungesund"));
    expect(await screen.findByText("Nichts passt zu diesen Filtern.")).toBeInTheDocument();
  });
});

describe("profile", () => {
  test("saves the form", async () => {
    const server = serve({ "PUT /profile": { ...profile, kcal_calculated: 1999 } });
    start("#/profil");
    await user.click(await button("Vegan"));
    fireEvent.change(screen.getByLabelText("Geburtstag"), { target: { value: "1994-08-02" } });
    await user.click(await button("Abnehmen"));
    const weight = screen.getByLabelText("Gewicht (kg)");
    await user.clear(weight);
    await user.type(weight, "80.5");
    await user.type(screen.getByLabelText(/Unverträglichkeiten/), "Pilze");
    await user.type(screen.getByLabelText(/Kalorienziel/), "1900");
    await user.click(await button("Speichern"));
    expect(await screen.findByText(/neu berechnet/)).toBeInTheDocument();
    expect(server.of("PUT /profile")[0]?.body).toMatchObject({
      diet: "vegan", goal: "lose", birth_date: "1994-08-02", weight_kg: 80.5, avoid: "Pilze", kcal_target: 1900,
    });
    expect(screen.getByText("1.999 kcal")).toBeInTheDocument();
  });

  test("reports errors and a missing key", async () => {
    serve({ "PUT /profile": fail(422, "Ungültig"), "GET /config": { ...config, ai_ready: false, user: "default" } });
    start("#/profil");
    expect(await screen.findByText(/kein OpenRouter-Schlüssel/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Geburtstag"), { target: { value: "1994-08-02" } });
    await user.click(await button("Speichern"));
    expect(await screen.findByText("Ungültig")).toBeInTheDocument();
  });

  test("error while loading", async () => {
    serve({ "GET /profile": fail(500, "Weg") });
    start("#/profil");
    expect(await screen.findByText("Weg")).toBeInTheDocument();
  });
});

describe("installing", () => {
  test("offers it on Android, once", async () => {
    serve();
    start("#/profil");
    expect(await screen.findByText(/In Chrome oben rechts/)).toBeInTheDocument();
    const prompt = vi.fn(async () => undefined);
    const offer = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), { prompt });
    fireEvent(window, offer);
    expect(offer.defaultPrevented).toBe(true);
    await user.click(await button("App installieren"));
    expect(prompt).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button", { name: "App installieren" })).not.toBeInTheDocument();
    fireEvent(window, new Event("appinstalled"));
    expect(await screen.findByText(/jetzt bei deinen Apps/)).toBeInTheDocument();
  });

  test("says nothing inside of the installed app", async () => {
    vi.spyOn(window, "matchMedia").mockReturnValue({ matches: true } as MediaQueryList);
    serve();
    start("#/profil");
    await screen.findByText("KI und Daten");
    expect(screen.queryByText("Als App installieren")).not.toBeInTheDocument();
  });
});

test("tabs and an unknown advice state", async () => {
  serve({ "GET /summary/week": week({ advice: { ...advice, foods: [], gaps: advice.gaps.slice(0, 1) }, score: null, best: null, worst: null }) });
  start();
  for (const [link, title] of [["Woche", /bis/], ["Verlauf", "Verlauf"], ["Profil", "Profil"], ["Heute", "Heute"]] as const) {
    await user.click(screen.getByRole("link", { name: link }));
    await heading(title);
  }
});
