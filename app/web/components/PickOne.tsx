"use client";

import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";

// Pick one thing from a list: a box that opens the whole list to browse, or takes typing (part of a name or a code).
// Unlike a browser's own type-in list, the whole list is there again when something is already chosen. fold: each
// section (a country, a region) starts closed with its count, for lists of hundreds. any: a first row meaning no
// choice. free: turns typing that is not on the list into a choice (a code the app may still know).
export type Choice = { id: string; name: string; note?: string; also?: string };
export type ChoiceSection = { title: string; items: Choice[] };

// Things that each lie in a country (airports, ports), as one section a country: your own countries first, then A to Z.
export function byCountry<T>(list: T[], country: (x: T) => string | null | undefined, choice: (x: T) => Choice, mine: string[]): ChoiceSection[] {
  const by = new Map<string, Choice[]>();
  for (const x of list) { const c = country(x) || "Country not known"; by.set(c, [...(by.get(c) ?? []), choice(x)]); }
  const at = (c: string) => { const i = mine.indexOf(c); return i < 0 ? mine.length : i; };
  return [...by.keys()].sort((a, b) => at(a) - at(b) || a.localeCompare(b)).map((title) => ({ title, items: by.get(title)! }));
}

const MOST = 300; // rows drawn at once; typing narrows the rest
const flat = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

type Row = { kind: "head"; title: string; n: number; open: boolean } | { kind: "pick"; c: Choice; under?: string };

export default function PickOne({ sections, value, onChange, label, placeholder = "Type or pick", any, fold = false, width = 170, free, title, loading }: {
  sections: ChoiceSection[]; value: string; onChange: (id: string) => void; label: string; placeholder?: string; any?: string; fold?: boolean;
  width?: number; free?: (typed: string) => Choice | null; title?: string; loading?: boolean;
}) {
  const id = useId();
  const box = useRef<HTMLSpanElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState<string | null>(null); // null: nothing typed since it opened
  const [at, setAt] = useState(-1);
  const [unfolded, setUnfolded] = useState<Set<string>>(new Set());

  const current = useMemo(() => {
    for (const s of sections) { const c = s.items.find((x) => x.id === value); if (c) return c; }
    return undefined;
  }, [sections, value]);
  // What typing is matched against, once per list.
  const words = useMemo(() => {
    const seen = new Set<string>();
    return sections.flatMap((s) => s.items.filter((c) => !seen.has(c.id) && seen.add(c.id)).map((c) => ({ c, under: s.title,
      name: flat(c.name), codes: flat(`${c.id} ${c.also ?? ""}`).split(/[\s,]+/), all: flat(`${c.name} ${c.id} ${c.also ?? ""} ${fold ? s.title : ""}`) })));
  }, [sections, fold]);

  const { rows, more } = useMemo(() => {
    const out: Row[] = [];
    const t = flat(typed ?? "").trim();
    let more = 0;
    if (t) {
      const parts = t.split(/\s+/);
      const rank = (w: (typeof words)[number]) => (w.name === t || w.codes.includes(t) ? 0 : w.name.startsWith(t) ? 1 : w.name.includes(` ${t}`) ? 2 : 3);
      const hits = words.filter((w) => parts.every((p) => w.all.includes(p))).map((w) => ({ w, r: rank(w) })).sort((a, b) => a.r - b.r);
      hits.slice(0, MOST).forEach(({ w }) => out.push({ kind: "pick", c: w.c, under: fold ? w.under : undefined }));
      more = Math.max(0, hits.length - MOST);
      const own = !hits.length || hits[0].r > 0 ? free?.((typed ?? "").trim()) : null;
      if (own && !hits.some((h) => h.w.c.id === own.id)) out.push({ kind: "pick", c: own });
    } else {
      if (any) out.push({ kind: "pick", c: { id: "", name: any } });
      for (const s of sections) {
        if (!s.items.length) continue;
        const isOpen = !fold || unfolded.has(s.title);
        if (s.title) out.push({ kind: "head", title: s.title, n: s.items.length, open: isOpen });
        if (isOpen) s.items.forEach((c) => out.push({ kind: "pick", c }));
      }
    }
    return { rows: out, more };
  }, [typed, words, sections, unfolded, any, fold, free]);
  const canStop = (r?: Row) => !!r && (r.kind === "pick" || fold);

  const show = () => {
    if (open) return;
    setTyped(null);
    const home = fold ? sections.find((s) => s.items.some((c) => c.id === value))?.title : undefined;
    setUnfolded(new Set(home ? [home] : []));
    setOpen(true);
    setAt(-1);
    input.current?.select(); // the box may still hold the cursor from the last pick: typing starts afresh
  };
  const close = () => { setOpen(false); setTyped(null); setAt(-1); };
  const pick = (c: Choice) => { close(); if (c.id !== value) onChange(c.id); };
  const toggle = (t: string) => setUnfolded((o) => { const n = new Set(o); if (n.has(t)) n.delete(t); else n.add(t); return n; });

  // The list is drawn over everything (no card or panel cuts it off), under the box, or above it where there is more room.
  useLayoutEffect(() => {
    const el = pop.current;
    if (!open || !el) return;
    try { el.showPopover(); } catch { /* an old browser shows it in place */ }
    const place = () => {
      const i = input.current;
      if (!i) return;
      const r = i.getBoundingClientRect();
      const zoom = r.width / (i.offsetWidth || 1) || 1; // the text size setting
      const wide = Math.max(r.width, Math.min(340 * zoom, window.innerWidth - 16));
      const below = window.innerHeight - r.bottom - 10, above = r.top - 10;
      const up = below < 220 && above > below;
      el.style.width = `${wide / zoom}px`;
      el.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - wide - 8)) / zoom}px`;
      el.style.top = up ? "auto" : `${(r.bottom + 3) / zoom}px`;
      el.style.bottom = up ? `${(window.innerHeight - r.top + 3) / zoom}px` : "auto";
      el.style.maxHeight = `${Math.min(380 * zoom, up ? above : below) / zoom}px`;
    };
    place();
    const now = el.querySelector<HTMLElement>("[aria-selected=true]");
    if (now) el.scrollTop = now.offsetTop - 60;
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) close(); };
    const moved = (e: Event) => { if (e.target !== el) place(); };
    document.addEventListener("mousedown", away);
    document.addEventListener("focusin", away);
    window.addEventListener("scroll", moved, true);
    window.addEventListener("resize", place);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("focusin", away);
      window.removeEventListener("scroll", moved, true);
      window.removeEventListener("resize", place);
    };
  }, [open]);
  useEffect(() => { if (open && at >= 0) pop.current?.querySelector(`[data-i="${at}"]`)?.scrollIntoView({ block: "nearest" }); }, [at, open]);

  const step = (d: 1 | -1) => {
    let i = at;
    do i += d; while (i >= 0 && i < rows.length && !canStop(rows[i]));
    if (i >= 0 && i < rows.length) setAt(i);
  };
  const act = (r?: Row) => { if (r?.kind === "pick") pick(r.c); else if (r) toggle(r.title); };
  const key = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (!open) show(); else step(e.key === "ArrowDown" ? 1 : -1); }
    else if (e.key === "Enter" && open) { e.preventDefault(); act(rows[at >= 0 ? at : typed !== null ? rows.findIndex((r) => r.kind === "pick") : -1]); }
    else if (e.key === "Tab" && open && typed) { // the whole name typed, then on to the next box
      const r = rows.find((x) => x.kind === "pick");
      if (r?.kind === "pick" && flat(r.c.name) === flat(typed).trim()) pick(r.c);
    } else if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); close(); }
  };
  return (
    <span className="pick" ref={box} title={title}>
      {label && <label htmlFor={id}>{label}</label>}
      <input id={id} ref={input} className="pick-box" role="combobox" aria-expanded={open} aria-controls={`${id}-list`} aria-autocomplete="list" aria-label={label || placeholder}
        aria-activedescendant={open && at >= 0 ? `${id}-${at}` : undefined} autoComplete="off" spellCheck={false} style={{ width }}
        value={open && typed !== null ? typed : current?.name ?? (value || (any ?? ""))} placeholder={placeholder}
        onFocus={(e) => e.target.select()} onClick={show} onKeyDown={key}
        onChange={(e) => { const t = e.target.value; if (!open) { setOpen(true); setUnfolded(new Set()); } setTyped(t); setAt(-1); }} />
      {open && (
        <div className="pick-list" id={`${id}-list`} role="listbox" aria-label={label || placeholder} ref={pop} popover="manual" onMouseDown={(e) => e.preventDefault()}>
          {rows.map((r, i) => r.kind === "head"
            ? fold
              ? <button type="button" key={`h${r.title}`} id={`${id}-${i}`} data-i={i} tabIndex={-1} className={`pick-fold${i === at ? " at" : ""}`} aria-expanded={r.open} onClick={() => toggle(r.title)}>
                <span aria-hidden>{r.open ? "▾" : "▸"}</span> {r.title} <span className="muted">{r.n.toLocaleString()}</span></button>
              : <div key={`h${r.title}`} className="pick-head">{r.title}</div>
            : <div key={`${i}-${r.c.id}`} id={`${id}-${i}`} data-i={i} role="option" aria-selected={r.c.id === value} className={`pick-row${i === at ? " at" : ""}${fold && typed === null && r.c.id ? " in" : ""}`} onClick={() => pick(r.c)}>
              <span>{r.c.name}</span>{(r.c.note || r.under) && <span className="muted">{[r.under, r.c.note].filter(Boolean).join(" · ")}</span>}</div>)}
          {!rows.length && <div className="pick-none muted">{loading ? "Loading…" : "Nothing matches."}</div>}
          {more > 0 && <div className="pick-none muted">{more.toLocaleString()} more: type more of the name.</div>}
        </div>
      )}
    </span>
  );
}
