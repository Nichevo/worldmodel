"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { PinDialog, WatchPlaceDialog } from "@/components/whatsnew/Dialogs";
import { toast } from "@/lib/ai";
import { allNotes, notesApi, onNotesChange, type Note } from "@/lib/whatsnew";
import { dayText } from "@/lib/format";

// On a country page: watch it, pin it to a board, and your notes on it (notes on the country, and date notes for it).
export default function CountryMine({ entity, name }: { entity: string; name: string }) {
  const [dialog, setDialog] = useState<"watch" | "pin" | null>(null);
  const [notes, setNotes] = useState<Note[]>([]);
  const [writing, setWriting] = useState(false);
  const [text, setText] = useState("");
  useEffect(() => {
    let live = true;
    const load = () => allNotes().then((all) => live && setNotes(all.filter((n) => n.entity === entity && (n.kind === "country" || n.kind === "date"))));
    load();
    const off = onNotesChange(load);
    return () => { live = false; off(); };
  }, [entity]);
  return (
    <div className="small" style={{ margin: "6px 0" }}>
      <button className="link small" onClick={() => setDialog("watch")} title="Fighting, earthquakes, events, CrisisWatch, Stress now and warning signs here, on the Briefing">Watch {name}…</button>
      {" · "}<button className="link small" onClick={() => setDialog("pin")}>Pin to a board…</button>
      {" · "}<button className="link small" onClick={() => setWriting(!writing)}>Add a note</button>
      {writing && <form className="row" style={{ gap: 6, marginTop: 4 }} onSubmit={(e) => {
        e.preventDefault();
        notesApi.add({ kind: "country", entity, text }).then(() => { setText(""); setWriting(false); toast("Note kept. Mine > Notes"); })
          .catch((x) => toast(String(x.message || x)));
      }}><input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} required autoFocus style={{ flex: 1 }} placeholder={`A note on ${name}`} />
        <button type="submit" className="small">Keep</button></form>}
      {notes.length > 0 && <ul className="since-list">{notes.slice(0, 5).map((n) => (
        <li key={n.id}><span className="note-mark">✎</span> {n.kind === "date" ? <b>{dayText(n.date)}: </b> : null}{n.text}</li>))}
        {notes.length > 5 && <li><Link href={`/notes`}>All {notes.length} notes</Link></li>}</ul>}
      {dialog === "watch" && <WatchPlaceDialog entity={entity} entityName={name} onClose={() => setDialog(null)} />}
      {dialog === "pin" && <PinDialog card={{ kind: "country", entity, title: name }} onClose={() => setDialog(null)} />}
    </div>
  );
}
