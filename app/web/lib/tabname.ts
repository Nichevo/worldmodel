// What the open page is about (a country, a city, a figure), for the browser tab's name.
import { useEffect } from "react";

let name = "";
const listeners = new Set<() => void>();
const set = (x: string) => { name = x; listeners.forEach((f) => f()); };

export const tabName = {
  get: () => name,
  subscribe: (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; },
};

export function useTabName(about: string | null | undefined) {
  useEffect(() => { set(about ?? ""); return () => set(""); }, [about]);
}
