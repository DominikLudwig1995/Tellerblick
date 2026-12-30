import "@testing-library/jest-dom/vitest";
import "fake-indexeddb/auto";
import { cleanup } from "@testing-library/react";

// jsdom has no layout and no pictures
window.scrollTo = (() => Promise.resolve()) as unknown as typeof window.scrollTo; // what new browsers return
window.matchMedia = ((query: string) => ({ matches: false, media: query })) as unknown as typeof window.matchMedia;
URL.createObjectURL = () => "blob:preview";
URL.revokeObjectURL = () => undefined;

afterEach(() => {
  cleanup();
  location.hash = "";
});
