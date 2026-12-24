"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import Fold from "@/components/Fold";
import Grid from "@/components/Grid";
import { api, type GuideHow, type GuideRow } from "@/lib/api";
import { countText } from "@/lib/format";
import { HOW_CLASS, ago } from "@/lib/guide";

// The Source guide: every source under its subject, one line per subject. Press a subject for its sources and a source
// for its own page. A search or a filter opens the subjects it finds something in.
export default function GuidePage() {
  const [rows, setRows] = useState<GuideRow[] | null>(null);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [subjects, setSubjects] = useState<string[]>([]);
  const [how, setHow] = useState<GuideHow | "all">("all");
  const [q, setQ] = useState("");
  const [pressed, setPressed] = useState<Record<string, boolean>>({}); // the subjects you opened or folded yourself
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.guide().then((g) => { setRows(g.sources); setLabels(g.labels); setSubjects(g.subjects); }).catch((e) => setError(String(e.message || e)));
  }, []);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const r of rows ?? []) c[r.how] = (c[r.how] ?? 0) + 1;
    return c;
  }, [rows]);
  const needle = q.trim().toLowerCase();
  const filtered = !!needle || how !== "all";
  const groups = useMemo(() => {
    const shown = (rows ?? []).filter((r) => (how === "all" || r.how === how)
      && (!needle || `${r.name} ${r.short_name} ${r.publisher} ${r.source_id} ${r.subject} ${r.tables.join(" ")}`.toLowerCase().includes(needle)));
    return subjects.map((s) => ({ subject: s, list: shown.filter((r) => r.subject === s) })).filter((g) => g.list.length);
  }, [rows, subjects, how, needle]);
  useEffect(() => { setPressed({}); }, [needle, how]);
  const isOpen = (s: string) => pressed[s] ?? filtered;
  const all = groups.length > 0 && groups.every((g) => isOpen(g.subject));

  if (error) return <p className="error">{error}</p>;
  return (
    <Grid>
      <div>
        <h1>Source guide</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          Every source the app reads, by subject. Press one for how it comes in, what it sends, what is kept from it and notes on its API.
          Put together from the source list, the API register and the warehouse itself, so it follows each update.{" "}
          <a href="/api/v1/guide.md">Save the whole guide as Markdown</a>
        </p>
      </div>
      <div className="card">
        <div className="chips-row">
          <input type="search" placeholder="Search sources or tables" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search sources" style={{ width: 220 }} />
          <div className="seg small" role="group" aria-label="How it comes in">
            <button className={how === "all" ? "on" : ""} aria-pressed={how === "all"} onClick={() => setHow("all")}>All {rows?.length ?? ""}</button>
            {(Object.keys(labels) as GuideHow[]).filter((k) => counts[k]).map((k) => (
              <button key={k} className={how === k ? "on" : ""} aria-pressed={how === k} onClick={() => setHow(k)}>{labels[k]} {counts[k]}</button>
            ))}
          </div>
          {groups.length > 1 && <button className="small" onClick={() => setPressed(Object.fromEntries(groups.map((g) => [g.subject, !all])))}>{all ? "Fold every subject" : "Open every subject"}</button>}
        </div>
        {!rows ? <p className="muted">Loading…</p> : groups.length === 0 ? <p className="muted">No source matches.</p> : groups.map((g) => (
          <Fold key={g.subject} open={isOpen(g.subject)} onOpen={(o) => setPressed({ ...pressed, [g.subject]: o })} head={<>
            <b className="guide-subject">{g.subject}</b>
            <span className="small muted guide-count">{g.list.length} {g.list.length === 1 ? "source" : "sources"}</span>
            {!isOpen(g.subject) && <span className="grow one-line small ink-2">{g.list.map((r) => r.short_name).join(", ")}</span>}
          </>}>
            <div style={{ overflowX: "auto" }}>
              <table className="guide-table">
                <thead><tr><th>Source</th><th>How it comes</th><th className="num">Rows kept</th><th>Fetched</th><th>Updates</th><th>Licence</th></tr></thead>
                <tbody>
                  {g.list.map((r) => (
                    <tr key={r.source_id}>
                      <td><Link href={`/guide/${r.source_id}`}><b>{r.name}</b></Link>{r.publisher && r.publisher !== r.name ? <div className="small muted">{r.publisher}</div> : null}</td>
                      <td className="nowrap"><span className={`status ${HOW_CLASS[r.how]}`}>{labels[r.how]}</span></td>
                      <td className="num nowrap" title={r.tables.length ? `In ${r.tables.join(", ")}` : undefined}>{r.rows ? countText(r.rows) : <span className="muted">–</span>}</td>
                      <td className="small nowrap">{ago(r.fetched)}</td>
                      <td className="small">{r.cadence}</td>
                      <td className="small">{r.licence}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Fold>
        ))}
      </div>
    </Grid>
  );
}
