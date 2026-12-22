"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import Flag from "@/components/Flag";
import { JUMP_ITEMS } from "@/components/Nav";
import { api, type SearchHit } from "@/lib/api";
import { MAP_LAYERS, mapIndicatorHref, mapLayersHref } from "@/lib/workspace";

// Ctrl+K (Cmd+K on a Mac): one box to jump anywhere: a country, region or bloc, a dataset on
// the map, a map layer, a page, or one view of a page (Satellite's Night lights). Arrow keys move, Enter opens, Esc closes.
type Item = { key: string; kind: "Country" | "Dataset" | "Layer" | "Page" | "View"; label: string; detail: string; href: string; entity?: string };

const PAGES: Item[] = JUMP_ITEMS.map((j) => ({ key: `p:${j.href}`, kind: j.view ? "View" as const : "Page" as const, label: j.label, detail: j.detail, href: j.href }));
const LAYERS: Item[] = MAP_LAYERS.map((m) => ({ key: `l:${m.id}`, kind: "Layer" as const, label: m.label, detail: m.hint ?? "Map layer", href: mapLayersHref(m.letter) }));

function score(text: string, q: string): number {
  const t = text.toLowerCase();
  if (t.startsWith(q)) return 3;
  if (t.split(/[\s(,/-]+/).some((w) => w.startsWith(q))) return 2;
  return t.includes(q) ? 1 : 0;
}

export default function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [at, setAt] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      } else if (e.key === "Escape") setOpen(false);
    };
    const show = () => setOpen(true); // the phone bar's Search button
    window.addEventListener("keydown", key);
    window.addEventListener("worldmodel-search", show);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("worldmodel-search", show); };
  }, []);
  useEffect(() => {
    if (open) { setQ(""); setHits([]); setAt(0); setTimeout(() => input.current?.focus(), 0); }
  }, [open]);
  useEffect(() => {
    const t = q.trim();
    if (t.length < 2) { setHits([]); return; }
    let live = true;
    const timer = setTimeout(() => api.search(t).then((r) => live && setHits(r)).catch(() => live && setHits([])), 120);
    return () => { live = false; clearTimeout(timer); };
  }, [q]);
  const items = useMemo(() => {
    const t = q.trim().toLowerCase();
    const found: Item[] = hits.slice(0, 8).map((h) => h.kind === "entity"
      ? { key: `e:${h.id}`, kind: "Country", label: h.name, detail: h.detail.replace("_", " "), href: `/entity/${h.id}`, entity: h.id }
      : { key: `i:${h.id}`, kind: "Dataset", label: h.name, detail: `${h.detail} · on the map`, href: mapIndicatorHref(h.id) });
    if (!t) return PAGES.slice(0, 8);
    const rank = (list: Item[], n: number) => list.map((i) => [i, score(i.label, t) * 2 + (score(i.detail, t) ? 1 : 0)] as const)
      .filter(([, s]) => s > 0).sort((a, b) => b[1] - a[1]).slice(0, n).map(([i]) => i);
    return [...found.filter((f) => f.kind === "Country").slice(0, 5), ...rank(PAGES, 6), ...rank(LAYERS, 5), ...found.filter((f) => f.kind === "Dataset").slice(0, 5)];
  }, [q, hits]);
  useEffect(() => { setAt(0); }, [items.length, q]);
  if (!open) return null;
  const go = (i: Item | undefined) => {
    if (!i) return;
    setOpen(false);
    router.push(i.href);
  };
  return (
    <div className="cmdk-back" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
      <div className="cmdk card" role="dialog" aria-label="Jump to a country, dataset, map layer or page">
        <input ref={input} type="search" value={q} placeholder="Jump to a country, dataset, map layer or page…" aria-label="Jump to"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setAt((a) => Math.min(items.length - 1, a + 1)); }
            else if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(0, a - 1)); }
            else if (e.key === "Enter") go(items[at]);
          }} />
        <div className="cmdk-list" role="listbox">
          {items.map((i, n) => (
            <button key={i.key} role="option" aria-selected={n === at} className={n === at ? "on" : ""} onMouseEnter={() => setAt(n)} onClick={() => go(i)}>
              <span className="cmdk-kind small muted">{i.kind}</span>
              {i.entity && <Flag id={i.entity} />} <span className="cmdk-label">{i.label}</span>
              <span className="cmdk-detail small muted">{i.detail}</span>
            </button>
          ))}
          {q.trim().length >= 2 && !items.length && <p className="small muted" style={{ padding: 8 }}>Nothing matches.</p>}
        </div>
        <p className="small muted cmdk-foot">↑ ↓ to move · Enter to open · Esc to close · Ctrl+K any time</p>
      </div>
    </div>
  );
}
