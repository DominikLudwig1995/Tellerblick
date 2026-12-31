import { useState } from "react";
import { api, type ApiError } from "../api";
import type { Reminders } from "../types";
import { Section, useLoad } from "../ui";

const supported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

/** Asks for the permission and tells the server where to send the messages. */
async function register(key: string): Promise<void> {
  if ((await Notification.requestPermission()) !== "granted") {
    throw new Error("Benachrichtigungen sind für diese App gesperrt. Erlaube sie in den Einstellungen des Handys.");
  }
  const worker = await navigator.serviceWorker.ready;
  const device =
    (await worker.pushManager.getSubscription()) ??
    (await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }));
  await api.addDevice(device.toJSON());
}

export function RemindersCard({ say }: { say: (text: string) => void }) {
  const { data, set } = useLoad(() => api.reminders(), "reminders");
  const [busy, setBusy] = useState(false);
  if (!data?.available) return null;

  async function act(work: () => Promise<string | undefined>) {
    setBusy(true);
    try {
      const text = await work();
      if (text) say(text);
    } catch (e) {
      say((e as ApiError | Error).message || "Das hat nicht geklappt.");
    } finally {
      setBusy(false);
    }
  }

  const save = (change: Partial<Pick<Reminders, "meal_time" | "week">>) =>
    act(async () => {
      const next = { meal_time: data.meal_time, week: data.week, ...change };
      if (next.meal_time || next.week) await register(data.key);
      await api.saveReminders(next);
      set({ ...data, ...next });
      return undefined;
    });

  return (
    <Section title="Erinnerungen">
      {supported() ? (
        <>
          <label className="switch">
            <span>
              Heute noch nichts eingetragen
              <small>Nur an Tagen ohne Eintrag</small>
            </span>
            <input
              type="checkbox"
              role="switch"
              disabled={busy}
              checked={Boolean(data.meal_time)}
              onChange={(e) => save({ meal_time: e.target.checked ? "13:00" : null })}
            />
          </label>
          {data.meal_time && (
            <label>
              Uhrzeit
              <input
                type="time"
                required
                disabled={busy}
                value={data.meal_time}
                onChange={(e) => e.target.value && save({ meal_time: e.target.value })}
              />
            </label>
          )}
          <label className="switch">
            <span>
              Was diese Woche fehlt
              <small>Donnerstags um 17 Uhr, mit passenden Lebensmitteln</small>
            </span>
            <input
              type="checkbox"
              role="switch"
              disabled={busy}
              checked={data.week}
              onChange={(e) => save({ week: e.target.checked })}
            />
          </label>
          {(data.meal_time || data.week) && (
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await register(data.key);
                  const { sent } = await api.testReminder();
                  return sent ? "Die Probe ist unterwegs." : "Kein Gerät hat die Probe angenommen.";
                })
              }
            >
              Probe senden
            </button>
          )}
        </>
      ) : (
        <p>
          {/iPhone|iPad/.test(navigator.userAgent)
            ? "Auf dem iPhone gehen Erinnerungen erst, wenn Tellerblick als App installiert ist."
            : "Dieser Browser kann keine Benachrichtigungen empfangen."}
        </p>
      )}
    </Section>
  );
}
