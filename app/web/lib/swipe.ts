// The main map's "Swipe two layers": per map panel, which picture layer shows left of the handle
// (with everything else) and which shows right of it (alone over the map look). Kept for this visit.
import { useSyncExternalStore } from "react";

export type Swipe = { left: string; right: string }; // map layer letters
const swipes = new Map<string, Swipe>();
const listeners = new Set<() => void>();

export function setSwipe(panel: string, s: Swipe | null) {
  if (s) swipes.set(panel, s);
  else swipes.delete(panel);
  listeners.forEach((f) => f());
}

export function useSwipe(panel: string): Swipe | null {
  return useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, () => swipes.get(panel) ?? null, () => null);
}
