"use client";
// A group's card: what kind of group it is, whether an attack on one binds the others, how it decides,
// who leads it, its other kinds of member (observers, partners, candidates, suspended, leaving) and its
// share of the world's people and economy. Hidden for groups the app has no facts for (continents and the like).

import Link from "next/link";
import { useEffect, useState } from "react";
import Flag from "@/components/Flag";
import { geo, type GroupCardData, type GroupShares } from "@/lib/geopol";

export const ROLE_LABEL: Record<string, string> = {
  observer: "Observers", partner: "Partners", candidate: "Candidates", associate: "Associate members",
  suspended: "Suspended", leaving: "Leaving", invited: "Invited", "not taking part": "Members not taking part",
};

export function ShareBars({ shares, wide = 160 }: { shares: GroupShares; wide?: number }) {
  const rows = ([["people", "People", "#1c7ed6"], ["economy", "Economy", "#e8590c"]] as const).filter(([k]) => shares[k]);
  if (!rows.length) return null;
  return (
    <div className="small">
      {rows.map(([k, label, color]) => {
        const s = shares[k]!;
        return (
          <div key={k} style={{ display: "flex", gap: 6, alignItems: "center", whiteSpace: "nowrap" }} title={`${label}: ${(s.share * 100).toFixed(1)}% of the world in ${s.year}`}>
            <span style={{ width: 62, display: "inline-block" }}>{label}</span>
            <span style={{ display: "inline-block", flex: "none", width: wide, height: 8, background: "var(--rule, #e5e5e5)", borderRadius: 4, overflow: "hidden" }}>
              <span style={{ display: "block", width: `${Math.min(100, s.share * 100)}%`, height: "100%", background: color }} />
            </span>
            <b>{(s.share * 100).toFixed(s.share < 0.1 ? 1 : 0)}%</b>
          </div>
        );
      })}
    </div>
  );
}

export default function GroupCard({ group }: { group: string }) {
  const [g, setG] = useState<GroupCardData | null>(null);
  useEffect(() => {
    let live = true;
    geo.group(group).then((d) => live && setG(d)).catch(() => live && setG(null));
    return () => { live = false; };
  }, [group]);
  if (!g || (!g.kind && !g.roles.length)) return null;
  const byRole = new Map<string, GroupCardData["roles"]>();
  for (const r of g.roles) byRole.set(r.role, [...(byRole.get(r.role) ?? []), r]);
  const facts: [string, string | null | undefined][] = [
    ["Kind", g.kind_label], ["Founded", g.founded ? String(g.founded) : null], ["Headquarters", g.hq],
    ["An attack on one", g.defence], ["How it decides", g.decides], ["Who leads it", g.leads],
  ];
  return (
    <div className="card" id="group-card">
      <div className="card-head"><h3>About {g.short_name}</h3></div>
      <table className="small"><tbody>
        {facts.filter(([, v]) => v).map(([k, v]) => <tr key={k}><th style={{ textAlign: "left", paddingRight: 12 }}>{k}</th><td>{v}</td></tr>)}
      </tbody></table>
      <div style={{ marginTop: 8 }}><ShareBars shares={g.shares} wide={220} /></div>
      {[...byRole].map(([role, list]) => (
        <div key={role} style={{ marginTop: 8 }}>
          <b className="small">{ROLE_LABEL[role] ?? role} ({list.length})</b>
          <div>{list.map((r) => (
            <Link key={r.entity_id} href={`/entity/${r.entity_id}`} className="chip"
              title={[r.since ? `since ${r.since}` : "", r.note ?? ""].filter(Boolean).join(": ")}>
              <Flag id={r.entity_id} size={12} />{r.name}
            </Link>))}</div>
        </div>
      ))}
      <p className="caption">
        {g.site && <><a href={g.site} target="_blank" rel="noreferrer">Its own site</a> · </>}
        <Link href="/groups">All groups</Link>
        {g.checked_until && ` · Facts checked up to ${g.checked_until}.`}
      </p>
    </div>
  );
}
