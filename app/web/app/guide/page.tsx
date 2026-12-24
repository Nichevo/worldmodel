"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import Grid from "@/components/Grid";
import { api, type GuideHow, type GuideRow } from "@/lib/api";
import { HOW_CLASS, ago } from "@/lib/guide";

// The Source guide: every source, how it comes in, the tables it fills. Click one for its page.

export default function GuidePage() {
  const [rows, setRows] = useState<GuideRow[] | null>(null);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [how, setHow] = useState<GuideHow | "all">("all");
  const [q, setQ] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.guide().then((g) => { setRows(g.sources); setLabels(g.labels); }).catch((e) => setError(String(e.message || e)));
  }, []);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const r of rows ?? []) c[r.how] = (c[r.how] ?? 0) + 1;
    return c;
  }, [rows]);
  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (rows ?? []).filter((r) => (how === "all" || r.how === how)
      && (!t || `${r.name} ${r.short_name} ${r.publisher} ${r.source_id} ${r.tables.join(" ")}`.toLowerCase().includes(t)));
  }, [rows, how, q]);

  if (error) return <p className="error">{error}</p>;
  return (
    <Grid>
      <div>
        <h1>Source guide</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          Every source the app reads: how it comes in, what it sends, and what is kept from it (tables, columns with their units,
          example rows), with notes on its API. Put together from the source list, the API register and the warehouse itself, so it follows each update.{" "}
          <a href="/api/v1/guide.md">Save the whole guide as Markdown</a>
        </p>
      </div>
      <div className="card">
        <div className="chips-row">
          <input type="search" placeholder="Search sources or tables" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search sources" />
          <div className="seg small" role="group" aria-label="How it comes in">
            <button className={how === "all" ? "on" : ""} aria-pressed={how === "all"} onClick={() => setHow("all")}>All {rows?.length ?? ""}</button>
            {(Object.keys(labels) as GuideHow[]).filter((k) => counts[k]).map((k) => (
              <button key={k} className={how === k ? "on" : ""} aria-pressed={how === k} onClick={() => setHow(k)}>{labels[k]} {counts[k]}</button>
            ))}
          </div>
        </div>
        {!rows ? <p className="muted">Loading…</p> : (
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead><tr><th>Source</th><th>How it comes</th><th>Fills</th><th className="num">Rows kept</th><th>Fetched</th><th>Updates</th><th>Licence</th></tr></thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.source_id}>
                    <td><Link href={`/guide/${r.source_id}`}><b>{r.name}</b></Link><div className="small muted">{r.source_id} · {r.publisher}</div></td>
                    <td><span className={`status ${HOW_CLASS[r.how]}`}>{labels[r.how]}</span></td>
                    <td className="small">{r.tables.join(", ") || <span className="muted">nothing yet</span>}</td>
                    <td className="num">{r.rows ? r.rows.toLocaleString("en") : <span className="muted">–</span>}</td>
                    <td className="small nowrap">{ago(r.fetched)}</td>
                    <td className="small">{r.cadence}</td>
                    <td className="small">{r.licence}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Grid>
  );
}
