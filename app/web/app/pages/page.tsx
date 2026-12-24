"use client";

import Link from "next/link";
import { useState } from "react";
import Grid from "@/components/Grid";
import { GROUPS, isOffered } from "@/lib/menu";
import { useSettings, useViewOnly } from "@/lib/settings";

// Every page in the app, grouped as the menu has them, with each page's one-line note and a filter.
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
        const cols = [...new Set(g.links.map((l) => l.col ?? ""))];
        const links = g.links.filter((l) => l.href !== "/pages" && isOffered(l.href, s, viewOnly) && hit(`${l.label} ${l.hint ?? ""} ${l.col ?? ""} ${g.label} ${(l.subs ?? []).map((x) => x.label).join(" ")}`));
        if (!links.length) return null;
        return (
          <div key={g.label} className="card">
            <h2 style={{ marginTop: 0 }}>{g.label}</h2>
            <p className="small ink-2" style={{ marginTop: 0 }}>{g.hint}</p>
            {cols.map((c) => {
              const here = links.filter((l) => (l.col ?? "") === c);
              if (!here.length) return null;
              return (
                <div key={c}>
                  {c && <h3 className="small ink-2">{c}</h3>}
                  <ul className="all-pages">
                    {here.map((l) => <li key={l.href}><Link href={l.href}>{l.label}</Link>{l.hint && <span className="small ink-2"> {l.hint}</span>}
                      {l.subs && <span className="small"> · {l.subs.map((x, i) => <span key={x.href}>{i ? ", " : ""}<Link href={x.href}>{x.label}</Link></span>)}</span>}</li>)}
                  </ul>
                </div>
              );
            })}
          </div>
        );
      })}
    </Grid>
  );
}
