"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import Flag from "@/components/Flag";
import type { Found } from "@/lib/find";

// The found lines under their headings. The marked one is what Enter opens: the top one until the arrow keys or the mouse move it.
export default function FindList({ items, at, setAt, go, close }: { items: Found[]; at: number; setAt: (n: number) => void; go: (i: Found) => void; close: () => void }) {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => { list.current?.querySelector(".on")?.scrollIntoView({ block: "nearest" }); }, [at]);
  return (
    <div className="find-list" role="listbox" ref={list}>
      {items.map((i, n) => (
        <div key={i.key}>
          {i.group && i.group !== items[n - 1]?.group && <div className="find-head">{i.group}</div>}
          <div className={`find-row${n === at ? " on" : ""}`} onMouseMove={() => { if (n !== at) setAt(n); }}>
            <button role="option" aria-selected={n === at} onClick={() => go(i)} title={i.label}>
              {i.entity && <Flag id={i.entity} />} <b>{i.label}</b> <span className="small muted">{i.detail}</span>
            </button>
            {i.also && <Link className="small" href={i.also.href} onClick={close}>{i.also.label}</Link>}
            {n === at && <span className="find-enter" aria-hidden="true">Enter</span>}
          </div>
        </div>
      ))}
    </div>
  );
}

// The keys of a search box over a list: up and down move the mark, Enter opens it. Enter pressed before
// the figures and places are in waits for them.
export function useFindKeys<T>(q: string, items: T[], waiting: boolean, go: (i: T) => void) {
  const [at, setAt] = useState(0);
  const [entered, setEntered] = useState(false);
  useEffect(() => { setAt(0); setEntered(false); }, [q]);
  useEffect(() => {
    if (!entered || waiting) return;
    setEntered(false);
    if (items[at]) go(items[at]);
  }, [entered, waiting, items, at, go]);
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setAt(Math.min(items.length - 1, at + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAt(Math.max(0, at - 1)); }
    else if (e.key === "Enter" && (q.trim() || items.length)) { e.preventDefault(); setEntered(true); }
  };
  return { at: Math.min(at, Math.max(0, items.length - 1)), setAt, onKeyDown };
}
