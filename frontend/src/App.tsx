import { type ChangeEvent, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { type NewMeal, waitingChanges } from "./api";
import { isoDay } from "./lib";
import { connection } from "./offline";
import { flush, queue } from "./queue";
import { Icon, type IconName } from "./ui";
import { Capture } from "./views/Capture";
import { History } from "./views/History";
import { MealSheet } from "./views/MealSheet";
import { ProfileView } from "./views/ProfileView";
import { Today } from "./views/Today";
import { Week } from "./views/Week";

type Tab = "heute" | "woche" | "verlauf" | "profil";
const TABS: [Tab, string, IconName][] = [
  ["heute", "Heute", "today"],
  ["woche", "Woche", "week"],
  ["verlauf", "Verlauf", "history"],
  ["profil", "Profil", "profile"],
];

/** #/woche, #/woche/12 (meal 12 on top of it), #/heute/neu (new meal). The back button of the phone just works. */
export function parseHash(hash: string): { tab: Tab; sheet: string } {
  const [first = "", second = ""] = hash.replace(/^#\/?/, "").split("/");
  const tab = TABS.find(([t]) => t === first)?.[0];
  return tab ? { tab, sheet: second } : { tab: "heute", sheet: first === "neu" ? "neu" : "" };
}

function useRoute() {
  const [route, setRoute] = useState(() => parseHash(location.hash));
  useEffect(() => {
    const update = () => setRoute(parseHash(location.hash));
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  return route;
}

export function App() {
  const { tab, sheet } = useRoute();
  const [day, setDay] = useState(() => isoDay(new Date()));
  const [file, setFile] = useState<File | null>(null);
  const [waiting, setWaiting] = useState<NewMeal[]>([]);
  const [changes, setChanges] = useState(0);
  const offline = useSyncExternalStore(connection.subscribe, connection.offline);
  const [version, setVersion] = useState(0);
  const [toast, setToast] = useState("");
  const camera = useRef<HTMLInputElement>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const changed = useCallback(() => setVersion((v) => v + 1), []);

  const sync = useCallback(async () => {
    try {
      const result = await flush();
      if (result.rejected[0]) setToast(result.rejected[0]);
      if (result.stopped?.kind === "login") setToast("Bitte neu anmelden, dann wird alles gesendet, was wartet.");
      setWaiting(await queue.all());
      setChanges((await waitingChanges()).length);
      if (result.sent) changed();
    } catch {
      // private mode without a database: nothing can be waiting
    }
  }, [changed]);

  useEffect(() => {
    void sync();
    let seen = isoDay(new Date());
    // The app stays in memory for days: refresh when it comes back, and move on to the new day.
    const wake = () => {
      if (document.visibilityState !== "visible") return;
      const today = isoDay(new Date());
      if (today !== seen) {
        const old = seen;
        setDay((d) => (d === old ? today : d));
        seen = today;
      }
      changed();
      void sync();
    };
    const online = () => void sync();
    document.addEventListener("visibilitychange", wake);
    addEventListener("online", online);
    return () => {
      document.removeEventListener("visibilitychange", wake);
      removeEventListener("online", online);
    };
  }, [sync, changed]);

  // Reaching the server again (home network, VPN) does not always raise an "online" event.
  useEffect(() => {
    if (!waiting.length && !offline) return;
    const timer = setInterval(() => void sync(), 30_000);
    return () => clearInterval(timer);
  }, [waiting.length, offline, sync]);

  // Each change made without a connection moves the version on.
  useEffect(() => {
    void waitingChanges().then((list) => setChanges(list.length));
  }, [version]);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(""), 5000);
    return () => clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    scrollTo(0, 0); // in braces: new browsers return a promise here, which React would take for a cleanup
  }, [tab]);

  // Kept outside of React: opening from inside the app means the back button closes it again.
  const opened = useRef(false);
  const go = (path: string) => {
    opened.current = path.includes("/");
    location.hash = `#/${path}`;
  };
  const close = () => {
    if (opened.current) history.back();
    else location.replace(`#/${tab}`);
    opened.current = false;
  };

  function picked(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0];
    event.target.value = ""; // the same picture may be chosen again
    if (!chosen) return;
    setFile(chosen);
    go(`${tab}/neu`);
  }

  async function save(meal: NewMeal) {
    await queue.add(meal);
    setWaiting(await queue.all());
    setDay(isoDay(new Date(meal.eatenAt)));
    opened.current = false;
    location.replace("#/heute");
    void sync();
  }

  const open = (id: number) => go(`${tab}/${id}`);

  return (
    <>
      {offline && (
        <p className="offline" role="status">
          Offline, gespeicherter Stand.
          {changes > 0 && ` ${changes} ${changes === 1 ? "Änderung wartet" : "Änderungen warten"} auf das Netz.`}
        </p>
      )}
      <main key={tab}>
        {tab === "heute" && (
          <Today
            {...{ day, setDay, open, waiting, version, changed }}
            say={setToast}
            pickPhoto={() => gallery.current?.click()}
            describe={() => {
              setFile(null);
              go("heute/neu");
            }}
          />
        )}
        {tab === "woche" && (
          <Week
            version={version}
            open={open}
            showDay={(d) => {
              setDay(d);
              go("heute");
            }}
          />
        )}
        {tab === "verlauf" && <History open={open} version={version} />}
        {tab === "profil" && <ProfileView say={setToast} changed={changed} />}
      </main>

      <nav aria-label="Hauptmenü">
        {TABS.slice(0, 2).map(tabLink)}
        <button className="shutter" onClick={() => camera.current?.click()} aria-label="Essen fotografieren">
          <Icon name="camera" />
        </button>
        {TABS.slice(2).map(tabLink)}
      </nav>
      <input ref={camera} hidden type="file" accept="image/*" capture="environment" onChange={picked} data-testid="camera" />
      <input ref={gallery} hidden type="file" accept="image/*" onChange={picked} data-testid="gallery" />

      {sheet === "neu" && <Capture
          file={file}
          close={close}
          save={save}
          repeated={(title) => {
            changed();
            setToast(`${title} ist eingetragen.`);
            close();
          }}
        />}
      {/^\d+$/.test(sheet) && <MealSheet key={sheet} id={Number(sheet)} {...{ close, changed }} say={setToast} />}
      {toast && (
        <div className="toast" role="status" onClick={() => setToast("")}>
          {toast}
        </div>
      )}
    </>
  );

  function tabLink([name, label, icon]: (typeof TABS)[number]) {
    return (
      <a key={name} href={`#/${name}`} aria-current={tab === name ? "page" : undefined}>
        <Icon name={icon} />
        {label}
      </a>
    );
  }
}
