"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import Fold from "@/components/Fold";
import Grid from "@/components/Grid";
import { api, type HistoryEntry, type HistoryKind } from "@/lib/api";
import { clock, dayText, localDay } from "@/lib/format";
import { useRows } from "@/lib/rows";
import { useSettings } from "@/lib/settings";

// What you opened and looked at, by day: countries, popups, map views, pins and
// switched indicators. The two newest days are open and older ones are one line each, opened when pressed.
// The same thing opened again on one day is one line. Star an entry to keep it as a bookmark, add a note to
// remember why. Kept only on this computer.
const KINDS: { id: HistoryKind | ""; label: string }[] = [
  { id: "", label: "Everything" },
  { id: "page", label: "Countries and pages" },
  { id: "view", label: "Map views" },
  { id: "pin", label: "Pins" },
  { id: "indicator", label: "Indicator switches" },
  { id: "fetch", label: "Fetches" },
  { id: "ai", label: "AI questions" },
  { id: "highlight", label: "Highlights kept" },
];
const KIND_LABEL: Record<HistoryKind, string> = { page: "Page", view: "Map view", pin: "Pin", indicator: "Indicators", fetch: "Fetch", ai: "AI", highlight: "Kept" };

const NEWEST = 2; // days that start open
const FOUND = 200; // with a search or a filter on, days start open until this many lines show

function dayLabel(day: string): string {
  const diff = Math.round((new Date(`${localDay()}T12:00:00`).getTime() - new Date(`${day}T12:00:00`).getTime()) / 86_400_000);
  return diff === 0 ? "Today" : diff === 1 ? "Yesterday" : dayText(day, { weekday: true });
}

// The same page or view opened several times in a day: one line for the newest, with the others under it. One you
// starred or wrote a note on keeps a line of its own.
type Line = { e: HistoryEntry; again: HistoryEntry[] };
function joined(list: HistoryEntry[]): Line[] {
  const out: Line[] = [];
  const at = new Map<string, Line>();
  for (const e of list) {
    if (e.star || e.note) { out.push({ e, again: [] }); continue; }
    const key = `${e.kind}|${e.detail}|${e.title}`;
    const line = at.get(key);
    if (line) line.again.push(e);
    else { const made = { e, again: [] }; at.set(key, made); out.push(made); }
  }
  return out;
}

export default function HistoryPage() {
  const settings = useSettings();
  const [entries, setEntries] = useState<HistoryEntry[] | null>(null);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<HistoryKind | "">("");
  const [starred, setStarred] = useState(false);
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pressed, setPressed] = useState<Record<string, boolean>>({}); // the days you opened or folded yourself
  const filtered = !!(q || kind || starred || since || until);

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      api.history({ q: q || undefined, kind: kind || undefined, starred, since: since || undefined, until: until || undefined, limit: 2000 })
        .then((e) => { if (live) { setEntries(e); setError(null); } })
        .catch((e) => live && setError(String(e.message || e)));
    }, 200);
    return () => { live = false; clearTimeout(t); };
  }, [q, kind, starred, since, until]);

  // Entries carry UTC times; group them by the local day they happened.
  const days = useMemo(() => {
    const out = new Map<string, HistoryEntry[]>();
    for (const e of entries ?? []) {
      const key = localDay(new Date(e.at));
      const list = out.get(key);
      if (list) list.push(e); else out.set(key, [e]);
    }
    let before = 0;
    return [...out].map(([day, list], i) => {
      const lines = joined(list);
      const starts = filtered ? before < FOUND : i < NEWEST;
      before += lines.length;
      return { day, n: list.length, lines, starts };
    });
  }, [entries, filtered]);
  const isOpen = (d: { day: string; starts: boolean }) => pressed[d.day] ?? d.starts;
  const all = days.length > 0 && days.every(isOpen);
  const { rows: listed, more } = useRows(days, { step: 31, what: "days", again: `${q}|${kind}|${starred}|${since}|${until}` });

  const update = (id: string, patch: Partial<HistoryEntry>) =>
    setEntries((cur) => cur?.map((e) => (e.id === id ? { ...e, ...patch } : e)) ?? cur);
  const star = (e: HistoryEntry) => {
    update(e.id, { star: !e.star });
    api.markHistory(e.id, { star: !e.star }).catch(() => update(e.id, { star: e.star }));
  };

  return (
    <Grid>
      <div>
        <h1>History</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          What you opened and looked at, newest first. Click an entry to open it again; star it to keep it as a bookmark.
          Kept only on this computer{settings.history_paused ? "; logging is paused in Settings" : ""}. <Link href="/settings">Settings</Link>
        </p>
      </div>
      <div className="controls">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search history and notes" aria-label="Search history" style={{ width: 260 }} />
        <select value={kind} onChange={(e) => setKind(e.target.value as HistoryKind | "")} aria-label="What">
          {KINDS.map((k) => <option key={k.id} value={k.id}>{k.label}</option>)}
        </select>
        <label className="small"><input type="checkbox" checked={starred} onChange={(e) => setStarred(e.target.checked)} /> Starred only</label>
        <label className="small">From <input type="date" value={since} onChange={(e) => setSince(e.target.value)} /></label>
        <label className="small">to <input type="date" value={until} onChange={(e) => setUntil(e.target.value)} /></label>
        {days.length > 1 && <button className="small" onClick={() => setPressed(Object.fromEntries(days.map((d) => [d.day, !all])))}>{all ? "Fold every day" : "Open every day"}</button>}
      </div>
      {error && <p className="error">{error}</p>}
      {entries && entries.length === 0 && <p className="muted">Nothing here yet{q || kind || starred || since || until ? " for these filters" : ""}.</p>}
      {days.length > 0 && (
        <div className="card history-days">
          {listed.map((d) => (
            <Fold key={d.day} className="history-day" open={isOpen(d)} onOpen={(o) => setPressed({ ...pressed, [d.day]: o })} head={<>
              <span className="day">{dayLabel(d.day)}</span>
              <span className="muted small count">{d.n} {d.n === 1 ? "entry" : "entries"}</span>
              {!isOpen(d) && <span className="ink-2 small peek">{[...new Set(d.lines.map((l) => l.e.title))].slice(0, 8).join(", ")}</span>}
            </>}>
              <ul>
                {d.lines.map((l) => (
                  <Entry key={l.e.id} line={l} star={star} saveNote={(e, note) => {
                    update(e.id, { note });
                    api.markHistory(e.id, { note }).catch(() => {});
                  }} />))}
              </ul>
            </Fold>
          ))}
          {more}
        </div>)}
    </Grid>
  );
}

type Marks = { star: (e: HistoryEntry) => void; saveNote: (e: HistoryEntry, note: string) => void };

function Entry({ line, ...marks }: { line: Line } & Marks) {
  const [open, setOpen] = useState(false);
  const n = line.again.length;
  return (
    <>
      <Row e={line.e} {...marks} more={n > 0 && <button className="link small" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide the others" : `${n} more ${n === 1 ? "time" : "times"}`}</button>} />
      {open && line.again.map((e) => <Row key={e.id} e={e} {...marks} inside />)}
    </>
  );
}

function Row({ e, star, saveNote, more, inside }: { e: HistoryEntry; more?: ReactNode; inside?: boolean } & Marks) {
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState(e.note);
  return (
    <li className={`history-row${inside ? " inside" : ""}`}>
      <button className={`star${e.star ? " on" : ""}`} onClick={() => star(e)} aria-pressed={e.star} aria-label={e.star ? "Unstar" : "Star"} title={e.star ? "Starred" : "Star to keep as a bookmark"}>
        {e.star ? "★" : "☆"}
      </button>
      <span className="muted small time">{clock(e.at)}</span>
      <span className="chip kind">{KIND_LABEL[e.kind]}{e.detail === "popup" ? " · popup" : ""}</span>
      <span className="title">{e.url ? <Link href={e.url}>{e.title}</Link> : e.title}</span>
      <span className="acts">{more}<button className="link small" onClick={() => setEditing(!editing)}>{e.note ? "Edit note" : "Note"}</button></span>
      {e.note && !editing && <div className="note small ink-2">{e.note}</div>}
      {editing && (
        <form className="note-form" onSubmit={(ev) => { ev.preventDefault(); saveNote(e, note.trim()); setEditing(false); }}>
          <input type="text" value={note} onChange={(ev) => setNote(ev.target.value)} placeholder="Why this mattered" maxLength={2000} autoFocus aria-label="Note" />
          <button type="submit">Save</button>
        </form>
      )}
    </li>
  );
}
