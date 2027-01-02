import "@testing-library/jest-dom/vitest";
import "fake-indexeddb/auto";
import { cleanup, configure } from "@testing-library/react";
import { connection } from "../offline";
import { run } from "../store";

configure({ asyncUtilTimeout: 3000 }); // a busy machine may need longer than a second

// jsdom has no layout and no pictures
window.scrollTo = (() => Promise.resolve()) as unknown as typeof window.scrollTo; // what new browsers return
window.matchMedia = ((query: string) => ({ matches: false, media: query })) as unknown as typeof window.matchMedia;
URL.createObjectURL = () => "blob:preview";
URL.revokeObjectURL = () => undefined;

afterEach(async () => {
  cleanup();
  for (const name of ["answers", "changes"] as const) await run(name, "readwrite", (s) => s.clear());
  connection.set(false);
  localStorage.removeItem("tellerblick.user");
  location.hash = "";
});
