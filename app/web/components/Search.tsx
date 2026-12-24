"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useFindKeys } from "@/components/FindList";
import Flag from "@/components/Flag";
import { api, type SearchHit } from "@/lib/api";

type Props = { placeholder: string; kinds: ("entity" | "indicator")[]; onPick: (hit: SearchHit) => void };

// Pick a country, region, bloc or figure by typing its name (the menu bar's search is FindBox).
export default function Search({ placeholder, kinds, onPick }: Props) {
  const [q, setQ] = useState("");
  const [got, setGot] = useState<{ q: string; hits: SearchHit[] }>({ q: "", hits: [] });
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const want = q.trim(), only = kinds.join(), ask = want.length >= 2;

  useEffect(() => {
    if (!ask || got.q === want) return;
    let live = true;
    const done = (hits: SearchHit[]) => { if (live) setGot({ q: want, hits: hits.filter((h) => only.split(",").includes(h.kind)) }); };
    const t = setTimeout(() => api.search(want).then(done).catch(() => done([])), 150);
    return () => { live = false; clearTimeout(t); };
  }, [want, ask, got.q, only]);

  useEffect(() => {
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);

  const hits = ask ? got.hits : [];
  const pick = useCallback((h: SearchHit) => {
    onPick(h);
    setQ("");
    setOpen(false);
  }, [onPick]);
  const { at, setAt, onKeyDown } = useFindKeys(q, hits, ask && got.q !== want, pick);

  return (
    <div className="search" ref={box}>
      <input
        type="search"
        value={q}
        placeholder={placeholder}
        style={{ width: "100%" }}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onKeyDown={onKeyDown}
        aria-label={placeholder}
      />
      {open && hits.length > 0 && (
        <div className="results" role="listbox">
          {hits.map((h, n) => (
            <button key={`${h.kind}:${h.id}`} onClick={() => pick(h)} onMouseMove={() => { if (n !== at) setAt(n); }} role="option" aria-selected={n === at} className={n === at ? "on" : ""}>
              {h.kind === "entity" && <Flag id={h.id} />} {h.name} <span className="muted small">{h.kind === "indicator" ? h.unit || h.detail : h.within ?? h.detail.replaceAll("_", " ")}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
