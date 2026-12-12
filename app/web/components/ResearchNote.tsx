"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { openAsk } from "@/lib/ai";
import { useSettings } from "@/lib/settings";
import { pressuresApi, type Ours, type ResearchNoteData } from "@/lib/pressures";
import { KIND_TAG, noteShown, noteText } from "@/lib/research";

// A small "Research" link beside a forecast input, a score, a method, a map layer or a page: what studies found
// (newest first, each marked whether it agrees), a few plain facts, and the app's own result from your data where it
// has one. The notes live in the contract (catalogues/research.yaml), keyed by place: forecast.<family>.<input>,
// pressure.<id>, condition.<id>, page.<route>.<part>, layer.<id>, story.<id>, topic.<id>, indicator.<id>,
// term.<glossary id>, episode.<id>. `ours` given here wins over the API's own result. Hidden when Settings > Research
// links is off, and when there is no note for the key, so a key can be placed before its note is written.
// ResearchBlock shows the same note opened out (story endings, the glossary).

const cache = new Map<string, Promise<ResearchNoteData | null>>();
// Keys asked for in the same moment go in one request.
let waiting: { key: string; done: (n: ResearchNoteData | null) => void }[] = [];
let timer: ReturnType<typeof setTimeout> | null = null;

function noteFor(key: string): Promise<ResearchNoteData | null> {
  const known = cache.get(key);
  if (known) return known;
  const p = new Promise<ResearchNoteData | null>((done) => {
    waiting.push({ key, done });
    if (!timer) timer = setTimeout(() => {
      const batch = waiting;
      waiting = [];
      timer = null;
      pressuresApi.research(batch.map((b) => b.key), false)
        .then((r) => batch.forEach((b) => b.done(r.notes[b.key] ?? null)))
        .catch(() => batch.forEach((b) => { cache.delete(b.key); b.done(null); }));
    }, 30);
  });
  cache.set(key, p);
  return p;
}

const SAYS: Record<string, [string, string]> = { supports: ["Agrees", "var(--good, #2e7d32)"], mixed: ["Mixed", "#b7791f"], against: ["Disagrees", "var(--bad, #c8371e)"] };

function useNote(at: string, on: boolean) {
  const [note, setNote] = useState<ResearchNoteData | null>(null);
  useEffect(() => {
    if (!on || !at) return;
    let live = true;
    noteFor(at).then((n) => live && setNote(n));
    return () => { live = false; };
  }, [at, on]);
  useEffect(() => (on && note ? noteShown(at) : undefined), [at, on, note]);
  return note;
}

function useOurs(at: string, note: ResearchNoteData | null, want: boolean, given?: Ours | null) {
  const [mine, setMine] = useState<Ours | null | undefined>(undefined);
  useEffect(() => {
    if (!want || given !== undefined || mine !== undefined || !note?.ours_key) return;
    let live = true;
    pressuresApi.research([at]).then((r) => live && setMine(r.notes[at]?.ours ?? null)).catch(() => live && setMine(null));
    return () => { live = false; };
  }, [want, given, mine, note, at]);
  return given !== undefined ? given : mine;
}

/** The inside of a note: claim, facts, studies, the app's own result, and links out. */
export function NoteBody({ note, own }: { note: ResearchNoteData; own: Ours | null | undefined }) {
  const ask = () => openAsk({ title: `Research: ${note.claim}`, parts: [
    { key: "research", kind: "notes", label: "What the studies say", text: noteText({ ...note, ours: own ?? null }) }] });
  return (
    <>
      <b>{note.claim}</b>
      {note.facts.length > 0 && <ul style={{ margin: "4px 0", paddingLeft: 16 }}>{note.facts.map((f, i) => <li key={i}>{f}</li>)}</ul>}
      <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
        {note.studies.map((st) => (
          <div key={st.id}>
            <span style={{ color: SAYS[st.says]?.[1], fontWeight: 600 }}>{SAYS[st.says]?.[0] ?? st.says}</span>{" · "}
            <a href={st.url} target="_blank" rel="noreferrer" title={st.title}>{st.who} ({st.year})</a>
            {st.kind && KIND_TAG[st.kind] ? <span className="muted"> · {KIND_TAG[st.kind]}</span> : null}
            {st.free === false ? <span className="muted"> · paywalled</span> : st.free ? <span className="muted"> · free to read</span> : null}
            <div>{st.note || st.finding}</div>
            {st.covers && <div className="muted">Covers: {st.covers}{st.caveat ? `. Caveat: ${st.caveat}` : ""}</div>}
          </div>
        ))}
      </div>
      {note.ours_key && (
        <div style={{ marginTop: 8, paddingTop: 6, borderTop: "1px solid var(--line, #ddd)" }}>
          <b>In your data</b>{" "}
          {own === undefined ? <span className="muted">working it out…</span>
            : own ? <>{own.text}{own.href ? <> <Link href={own.href}>See the check →</Link></> : null}</>
            : <span className="muted">Not enough data yet to say.</span>}
        </div>
      )}
      <div className="muted" style={{ marginTop: 8 }}>
        <Link href={`/research?claim=${encodeURIComponent(note.main)}`}>All studies in the research library</Link>
        {" · "}<button className="link small" onClick={ask}>Ask AI about this research</button>
      </div>
    </>
  );
}

export default function ResearchNote({ at, ours, label = "Research" }: { at: string; ours?: Ours | null; label?: string }) {
  const s = useSettings();
  const on = s.research_links !== false;
  const note = useNote(at, on);
  const [open, setOpen] = useState(false);
  const own = useOurs(at, note, open, ours);
  const box = useRef<HTMLSpanElement | null>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);

  if (!on || !note || !note.studies.length) return null;
  return (
    <span ref={box} style={{ position: "relative", display: "inline-block" }}>
      <button className="link small" onClick={(e) => { e.stopPropagation(); setOpen((v) => !v); }} aria-expanded={open}
        title={note.claim}>{label} ({note.studies.length})</button>
      {open && (
        <div role="dialog" aria-label={`Research: ${note.claim}`} className="card small"
          style={{ position: "absolute", zIndex: 40, top: "1.6em", left: 0, width: "min(440px, 86vw)", maxHeight: 440, overflow: "auto",
            boxShadow: "0 6px 24px rgba(0,0,0,.18)", textAlign: "left", fontWeight: 400, whiteSpace: "normal" }}>
          <NoteBody note={note} own={own} />
        </div>
      )}
    </span>
  );
}

/** The same note opened out in the page, under a heading (story endings, glossary terms). Nothing when there is none. */
export function ResearchBlock({ at, title = "What research says", ours }: { at: string; title?: string; ours?: Ours | null }) {
  const s = useSettings();
  const on = s.research_links !== false;
  const note = useNote(at, on);
  const own = useOurs(at, note, true, ours);
  if (!on || !note || !note.studies.length) return null;
  return (
    <div className="card small research-block">
      <h3 style={{ marginTop: 0 }}>{title}</h3>
      <NoteBody note={note} own={own} />
    </div>
  );
}
