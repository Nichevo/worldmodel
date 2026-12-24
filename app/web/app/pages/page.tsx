"use client";

import Link from "next/link";
import { useState } from "react";
import Grid from "@/components/Grid";
import { GROUPS, headings, isOffered, menuRows } from "@/lib/menu";
import { useSettings, useViewOnly } from "@/lib/settings";

// Every page in the app, grouped as the menu has them, with each page's one-line note, its views and a filter.
export default function AllPages() {
  const s = useSettings();
  const viewOnly = useViewOnly();
  const [q, setQ] = useState("");
  const want = q.trim().toLowerCase();
  const hit = (t: string) => !want || t.toLowerCase().includes(want);
  return (
    <Grid>
      <div className="title-row">
        <h1>All pages</h1>
        <input type="search" placeholder="Filter pages" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter pages" autoFocus />
        <span className="muted small">Ctrl+K jumps to any page, country or dataset.</span>
      </div>
      {(s.favourites ?? []).length > 0 && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Your favourites</h2>
          <ul className="all-pages">{(s.favourites ?? []).filter((f) => hit(f.name)).map((f) => <li key={f.href}><Link href={f.href}>★ {f.name}</Link></li>)}</ul>
        </div>
      )}
      {GROUPS.map((g) => {
        // a page stays when it or one of its views matches; once words are typed, only the views that match are shown under it
        const rows = menuRows(g.links.filter((l) => l.href !== "/pages" && isOffered(l.href, s, viewOnly)))
          .map((r) => ({ ...r, own: hit(`${r.label} ${r.hint ?? ""} ${r.col ?? ""} ${g.label}`), views: want ? r.views.filter((v) => hit(`${v.label} ${v.hint ?? ""}`)) : r.views }))
          .filter((r) => r.own || r.views.length);
        if (!rows.length) return null;
        return (
          <div key={g.label} className="card">
            <h2 style={{ marginTop: 0 }}>{g.label}</h2>
            <p className="small ink-2" style={{ marginTop: 0 }}>{g.hint}</p>
            {headings(rows).map((c) => (
              <div key={c}>
                <h3 className="small ink-2">{c}</h3>
                <ul className="all-pages">
                  {rows.filter((r) => (r.col ?? "") === c).map((r) => (
                    <li key={r.href}><Link href={r.href}>{r.label}</Link>{r.hint && <span className="small ink-2"> {r.hint}</span>}
                      {r.views.length > 0 && <div className="small all-views">{r.views.map((v) => <Link key={v.href + v.label} href={v.href} title={v.hint}>{v.label}</Link>)}</div>}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        );
      })}
    </Grid>
  );
}
