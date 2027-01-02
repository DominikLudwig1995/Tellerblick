import "@fontsource-variable/bricolage-grotesque/index.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { api } from "./api";
import { App } from "./App";
import "./install"; // listens from the first moment, the offer comes only once
import { isoDay } from "./lib";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// A moment later, so the first screen has the connection for itself
setTimeout(() => void api.warm(isoDay(new Date())).catch(() => undefined), 3000);

if (import.meta.env.PROD && "serviceWorker" in navigator) {
  void navigator.serviceWorker.register("/sw.js").catch(() => undefined);
}
