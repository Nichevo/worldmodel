"use client";

import { useEffect, useState } from "react";
import type { StreamDirection } from "@/lib/stream";

// Which way time runs in stream charts. Shared by every stream chart and remembered in this
// browser, so picking "across" once keeps it across pages.
const KEY = "wm.streamDirection";

export function useStreamDirection(): [StreamDirection, (d: StreamDirection) => void] {
  const [dir, setDir] = useState<StreamDirection>("down");
  useEffect(() => {
    const v = window.localStorage.getItem(KEY);
    if (v === "down" || v === "across") setDir(v);
  }, []);
  const set = (d: StreamDirection) => { setDir(d); try { window.localStorage.setItem(KEY, d); } catch { /* private mode */ } };
  return [dir, set];
}

export default function StreamDirectionPick({ value, onChange }: { value: StreamDirection; onChange: (d: StreamDirection) => void }) {
  return (
    <div className="seg" role="group" aria-label="Which way time runs">
      <button className={value === "down" ? "on" : ""} aria-pressed={value === "down"} onClick={() => onChange("down")} title="Years run down the page">Time down</button>
      <button className={value === "across" ? "on" : ""} aria-pressed={value === "across"} onClick={() => onChange("across")} title="Years run left to right">Time across</button>
    </div>
  );
}
