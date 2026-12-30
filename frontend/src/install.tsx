// Installing as an app: Android offers it through an event, iPhones only through the share menu.
import { useSyncExternalStore } from "react";
import { Section } from "./ui";

interface InstallEvent extends Event {
  prompt(): Promise<unknown>;
}

let offer: InstallEvent | null = null;
let installed = false;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((listener) => listener());

addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault(); // the app shows its own button instead of the banner of the browser
  offer = event as InstallEvent;
  tell();
});
addEventListener("appinstalled", () => {
  offer = null;
  installed = true;
  tell();
});

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const runsAsApp = () => matchMedia("(display-mode: standalone)").matches;

export function InstallCard() {
  const event = useSyncExternalStore(subscribe, () => offer);
  const done = useSyncExternalStore(subscribe, () => installed);
  if (runsAsApp()) return null;
  const apple = /iPhone|iPad/.test(navigator.userAgent);
  return (
    <Section title="Als App installieren">
      {done ? (
        <p>Installiert. Du findest Tellerblick jetzt bei deinen Apps.</p>
      ) : event ? (
        <>
          <p>Tellerblick erscheint dann mit eigenem Symbol bei deinen Apps und startet ohne Browserleiste.</p>
          <button
            type="button"
            className="button"
            onClick={() => {
              offer = null; // an offer can be used only once
              tell();
              void event.prompt();
            }}
          >
            App installieren
          </button>
        </>
      ) : (
        <p>
          {apple
            ? "In Safari auf Teilen tippen, dann \u201eZum Home-Bildschirm\u201c."
            : "In Chrome oben rechts das Men\u00fc \u00f6ffnen und \u201eApp installieren\u201c w\u00e4hlen."}
        </p>
      )}
    </Section>
  );
}
