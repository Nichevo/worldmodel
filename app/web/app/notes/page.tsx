"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { notesApi, type Note } from "@/lib/whatsnew";
import { dayText } from "@/lib/format";

// Your notes (Mine > Notes): every note you left on a chart point, a date, a country or a spot on the map,
// with search, edit and delete, and a link to where it shows.
const KINDS: [string, string][] = [["", "All"], ["point", "On a figure"], ["date", "On a date"], ["country", "On a country"], ["place", "On the map"]];

export default function NotesPage() {
  const [items, setItems] = useState<Note[] | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const load = () => notesApi.list({ kind: kind || undefined, q: q || undefined })
    .then((r) => { setItems(r.items); setNames(r.names ?? {}); setErr(null); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [kind, q]); // eslint-disable-line react-hooks/exhaustive-deps
  const where = (n: Note) => {
    const e = n.entity ? names[n.entity] ?? n.entity : null;
    if (n.kind === "point") return <><Link href={`/indicator/${n.indicator}?entity=${n.entity}`}>{names[n.indicator ?? ""] ?? n.indicator}</Link>, {e}, {n.period}</>;
    if (n.kind === "date") return <>{dayText(n.date)}, {e ?? "every country"}</>;
    if (n.kind === "country") return <Link href={`/entity/${n.entity}`}>{e}</Link>;
    return <Link href={`/?at=${n.lon},${n.lat},6&show=your_notes`}>{n.title ?? `${n.lat?.toFixed(2)}, ${n.lon?.toFixed(2)}`}</Link>;
  };
  return (
    <div>
      <div className="title-row">
        <h1>Notes</h1>
        <div className="seg" role="group" aria-label="Kind">
          {KINDS.map(([k, l]) => <button key={k} className={kind === k ? "on" : ""} aria-pressed={kind === k} onClick={() => setKind(k)}>{l}</button>)}
        </div>
        <input type="search" placeholder="Search notes…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search notes" />
      </div>
      {err && <p className="error">{err}</p>}
      {!items ? <p className="muted">Loading…</p> : !items.length ? (
        <div className="card"><p>No notes{q || kind ? " match" : " yet"}. Add one from a chart&apos;s <b>More &gt; Add a note…</b>, a country page&apos;s notes card,
          or right-click the map: <b>Add a note here</b>.</p></div>
      ) : (
        <ul className="since-list notes-list">
          {items.map((n) => (
            <li key={n.id}>
              <div className="small muted">{where(n)} · {dayText(n.changed_at ?? n.created_at)}</div>
              {editing === n.id ? (
                <form onSubmit={(e) => { e.preventDefault(); notesApi.change(n.id, text).then(() => { setEditing(null); load(); }).catch((x) => setErr(String(x.message || x))); }}>
                  <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} style={{ width: "100%" }} autoFocus />
                  <button type="submit" className="small">Save</button> <button type="button" className="link small" onClick={() => setEditing(null)}>Cancel</button>
                </form>
              ) : (
                <div className="row"><span className="note-text">{n.text}</span><span className="spacer" />
                  <button className="link small" onClick={() => { setEditing(n.id); setText(n.text); }}>Edit</button>
                  <button className="link small" onClick={() => { if (window.confirm("Delete this note?")) notesApi.remove(n.id).then(load); }}>Delete</button></div>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="caption">Notes are kept in your user folder (notes.json) and go with your backups. Notes on figures and dates show on charts (Settings &gt; Look of charts: Notes on charts); notes on the map show with the map layer Your notes.</p>
    </div>
  );
}
