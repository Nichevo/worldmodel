"use client";

import Link from "next/link";
import { Suspense, useEffect, useMemo, useState } from "react";
import Grid from "@/components/Grid";
import { ShareBars, ROLE_LABEL } from "@/components/groups/GroupCard";
import { geo, type GroupRow } from "@/lib/geopol";

// Alliances, unions and blocs: every group the app knows, by kind (defence pacts, unions, economic
// blocs, regional bodies...), with members today, its other kinds of member and its share of the
// world's people and economy. A group's own page has the full card.
function GroupsPage() {
  const [d, setD] = useState<{ groups: GroupRow[]; kinds: Record<string, string>; checked_until: string | null } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<"people" | "economy" | "members" | "name">("economy");
  useEffect(() => { geo.groups().then(setD).catch((e) => setErr(String(e.message || e))); }, []);
  const rows = useMemo(() => {
    if (!d) return [];
    const t = q.trim().toLowerCase();
    const got = d.groups.filter((g) => g.kind && (!kind || g.kind === kind) && (!t || `${g.name} ${g.short_name}`.toLowerCase().includes(t)));
    const by = (g: GroupRow) => (sort === "people" ? g.shares.people?.share ?? -1 : sort === "economy" ? g.shares.economy?.share ?? -1 : sort === "members" ? g.members : 0);
    return sort === "name" ? got.sort((a, b) => a.short_name.localeCompare(b.short_name)) : got.sort((a, b) => by(b) - by(a));
  }, [d, kind, q, sort]);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const kinds = Object.entries(d.kinds).filter(([k]) => d.groups.some((g) => g.kind === k));
  return (
    <Grid>
      <h1 style={{ margin: 0 }}>Alliances, unions and blocs</h1>
      <p className="muted small">What each group is, who is in it today, who watches, partners, waits to join, is suspended or leaving,
        and how much of the world's people and economy its members hold. Open one for whether an attack on one binds the others,
        how it decides and who leads it.</p>
      <div className="chips-row small">
        <div className="seg">
          <button className={!kind ? "on" : ""} onClick={() => setKind("")}>All</button>
          {kinds.map(([k, label]) => <button key={k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{label}</button>)}
        </div>
        <input placeholder="Filter by name" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 160 }} />
        <label>Sort by <select value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
          <option value="economy">share of the world economy</option><option value="people">share of the world's people</option>
          <option value="members">members</option><option value="name">name</option>
        </select></label>
      </div>
      <div className="card">
        <table className="small">
          <thead><tr><th>Group</th><th>Kind</th><th>Founded</th><th>Members</th><th>Others</th><th>Share of the world</th></tr></thead>
          <tbody>
            {rows.map((g) => (
              <tr key={g.id}>
                <td><Link href={`/entity/${g.id}`}><b>{g.short_name}</b></Link>{g.short_name !== g.name && <div className="muted">{g.name}</div>}</td>
                <td>{g.kind_label}</td>
                <td>{g.founded ?? ""}</td>
                <td style={{ textAlign: "right" }}>{g.members}</td>
                <td>{Object.entries(g.roles).map(([r, n]) => { const w = (ROLE_LABEL[r] ?? r).toLowerCase(); return `${n} ${n === 1 ? w.replace(/s$/, "").replace(/members /, "member ") : w}`; }).join(", ")}</td>
                <td><ShareBars shares={g.shares} wide={120} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="caption">Memberships typed in from each group's own pages{d.checked_until ? `, checked up to ${d.checked_until}` : ""}.
          Shares add up the members' population and GDP (current US$) in the latest year with figures.</p>
      </div>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><GroupsPage /></Suspense>;
}
