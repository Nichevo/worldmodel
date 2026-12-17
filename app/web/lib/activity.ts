"use client";

// Tells the API that someone is using the app (clicks, keys, scrolling, a tab brought back), at most every 30
// seconds, so background work waits for a quiet moment (Settings > How the web app runs). A page left open on its
// own sends nothing: its own timers (live layers, the menu) do not count as someone using it.
import { useEffect } from "react";
import { send } from "@/lib/api";

const EVERY_MS = 30_000;
let last = 0;

function used(): void {
  const now = Date.now();
  if (now - last < EVERY_MS || document.hidden) return;
  last = now;
  send("POST", "/activity").catch(() => { last = 0; });
}

export function useActivity(): void {
  useEffect(() => {
    const kinds = ["pointerdown", "keydown", "wheel", "touchstart", "pointermove"] as const;
    for (const k of kinds) window.addEventListener(k, used, { passive: true });
    const back = () => { if (!document.hidden) used(); };
    document.addEventListener("visibilitychange", back);
    used();
    return () => {
      for (const k of kinds) window.removeEventListener(k, used);
      document.removeEventListener("visibilitychange", back);
    };
  }, []);
}
