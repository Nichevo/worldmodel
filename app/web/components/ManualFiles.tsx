"use client";

import { useEffect, useState } from "react";
import Fold from "@/components/Fold";
import { api, type ManualFile } from "@/lib/api";
import { dayText, utc } from "@/lib/format";

// Data status > Files you save yourself: sources whose sites need a sign-in or turn programs away. One line each, those
// with something to do now first; press one for its link, which file to save, its folder and the command that loads it.
export default function ManualFilesCard() {
  const [rows, setRows] = useState<ManualFile[] | null>(null);
  const [q, setQ] = useState("");
  useEffect(() => { api.manualFiles().then(setRows).catch(() => setRows([])); }, []);
  if (!rows || rows.length === 0) return null;
  const want = (r: ManualFile) => !q.trim() || `${r.name} ${r.source_id} ${r.what}`.toLowerCase().includes(q.trim().toLowerCase());
  const todo = rows.filter((r) => r.todo && want(r));
  const hand = rows.filter((r) => !r.todo && r.by_hand && want(r));
  const refused = rows.filter((r) => !r.todo && !r.by_hand && want(r));
  const line = (r: ManualFile) => (
    <Fold key={r.source_id} head={<>
      {r.todo && <span className={`status ${r.todo === "load" ? "ok" : "warn"}`}>{r.todo === "load" ? "Ready to load" : r.why}</span>}
      <span className="grow one-line"><b>{r.name}</b> <span className="small ink-2">{r.what}</span></span>
      <span className="small muted nowrap">{r.last_loaded ? `Loaded ${dayText(utc(r.last_loaded), { year: "auto" })}` : r.optional ? "Optional" : ""}</span>
    </>}>
      <p className="small">{r.what} <a href={r.get} target="_blank" rel="noreferrer">{r.todo === "load" ? "Source site" : "Download page"}</a></p>
      <p className="small ink-2">Save it in <code>{r.folder}</code> under the name the site gives it, then run <code>{r.command}</code>.
        {r.files.length > 0 && ` In the folder now: ${r.files.join(", ")}.`} {r.cadence}.</p>
    </Fold>);
  const rest = (label: string, list: ManualFile[]) => list.length > 0 && (
    <Fold start={!!q.trim()} key={`${label}${!!q.trim()}`} head={<span className="grow ink-2">{label} <span className="small muted">{list.length}</span></span>}>{list.map(line)}</Fold>);
  return (
    <div className="card" id="manual">
      <div className="card-head">
        <h3 style={{ margin: 0 }}>{todo.length ? `To save now (${todo.length})` : "Nothing to save now"}</h3>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a file" aria-label="Find a file" />
      </div>
      <p className="ink-2 small" style={{ marginTop: 4 }}>
        Press one for its download page. Save the file in the inbox, your Downloads or its own folder, and the next refresh (or <code>.\load.bat</code>) loads it.
      </p>
      {todo.map(line)}
      {rest("Up to date: only ever come from a file you save", hand)}
      {rest("Only when their site refuses a refresh", refused)}
      {todo.length + hand.length + refused.length === 0 && <p className="muted small">None match.</p>}
    </div>
  );
}
