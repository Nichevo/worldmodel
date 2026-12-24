import { useSyncExternalStore } from "react";

// Scroll to a part of the page that may not be there yet. It waits a few seconds for it to load, then keeps it in
// sight while the cards above it load and push it down, until you scroll yourself. Gives back a function that stops it.
const EVERY = 200, WAIT = 40, HOLD = 25; // milliseconds between looks; looks before giving up; looks it is held for
export function follow(find: () => Element | null, { smooth = false, found, missing }: { smooth?: boolean; found?: (el: Element) => void; missing?: () => void } = {}): () => void {
  let looks = 0, held = 0, el: Element | null = null, yours = false;
  const mine = () => { yours = true; };
  const signs = ["wheel", "touchmove", "keydown", "pointerdown"] as const;
  signs.forEach((s) => window.addEventListener(s, mine, { passive: true }));
  const stop = () => { clearInterval(timer); signs.forEach((s) => window.removeEventListener(s, mine)); };
  const look = () => {
    if (!el) {
      const at = find();
      if (at && at.getBoundingClientRect().height > 0) el = at; // an empty wrapper (a card with nothing to show) does not count
      if (el) { found?.(el); el.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" }); }
      else if (yours || ++looks > WAIT) { stop(); if (!yours) missing?.(); }
      return;
    }
    if (yours || ++held > HOLD) { stop(); return; }
    if (Math.abs(el.getBoundingClientRect().top - 80) > 120) el.scrollIntoView({ behavior: "auto", block: "start" });
  };
  const timer = setInterval(look, EVERY);
  return stop;
}

// What follows # in the address, again each time it changes. The app's own links change the address without the
// browser's "hashchange", so where the browser can say that the address changed (window.navigation), listen to that too.
type Navigation = { addEventListener(t: string, f: () => void): void; removeEventListener(t: string, f: () => void): void };
const nav = () => (window as unknown as { navigation?: Navigation }).navigation;
const subscribe = (f: () => void) => {
  const soon = () => queueMicrotask(f); // the address can change while React is drawing, which cannot take an update then
  window.addEventListener("hashchange", f);
  nav()?.addEventListener("currententrychange", soon);
  return () => { window.removeEventListener("hashchange", f); nav()?.removeEventListener("currententrychange", soon); };
};
export const useHash = () => useSyncExternalStore(subscribe, () => decodeURIComponent(window.location.hash.slice(1)), () => "");
