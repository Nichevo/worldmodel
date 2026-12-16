"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type RelFighting } from "@/lib/api";

// On a country's Religion card: a strip of years since 1946 with armed conflict on its ground (UCDP/PRIO), marked where
// the conflict was over religious claims or between sides of different religions (RELAC, 1975-2015), with Pew's latest
// government restrictions and social hostilities scores and how mixed the country's religions are.
export default function ReligionFightingStrip({ entity }: { entity: string }) {
  const [d, setD] = useState<RelFighting | null>(null);
  useEffect(() => {
    let live = true;
    api.entityReligionFighting(entity).then((x) => live && setD(x)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [entity]);
  if (!d) return null;
  const last = d.restrictions.at(-1);
  const mix = d.mix.at(-1);
  if (!d.conflict_years.length && !last && !mix) return null;
  const now = new Date().getFullYear();
  const years = Array.from({ length: now - 1946 + 1 }, (_, i) => 1946 + i);
  const war = new Set(d.conflict_years), claim = new Set(d.claim_years), ident = new Set(d.identity_years);
  const tone = (y: number) => (claim.has(y) ? "var(--series-7)" : ident.has(y) ? "var(--series-4)" : war.has(y) ? "var(--ink-2)" : "var(--surface-2)");
  const what = (y: number) => (claim.has(y) ? "armed conflict over religious claims" : ident.has(y) ? "armed conflict between sides of different religions"
    : war.has(y) ? "armed conflict" : "no armed conflict recorded");
  return (
    <div style={{ marginTop: 8 }}>
      <div className="small" style={{ fontWeight: 600 }}>Religion and fighting</div>
      <div style={{ display: "flex", gap: 1, height: 12, margin: "4px 0 2px" }} aria-label="Years with armed conflict">
        {years.map((y) => <i key={y} title={`${y}: ${what(y)}`} style={{ flex: 1, background: tone(y) }} />)}
      </div>
      <div className="chips-row small muted" style={{ justifyContent: "space-between" }}><span>1946</span><span>{now}</span></div>
      <div className="chips-row small">
        <span><i className="dot" style={{ background: "var(--ink-2)" }} /> Armed conflict ({d.conflict_years.length} years)</span>
        {d.relac_loaded && <span><i className="dot" style={{ background: "var(--series-7)" }} /> Over religious claims ({d.claim_years.length})</span>}
        {d.relac_loaded && <span><i className="dot" style={{ background: "var(--series-4)" }} /> Sides of different religions ({d.identity_years.length})</span>}
      </div>
      {(last || mix) && <p className="small" style={{ margin: "4px 0 0" }}>
        {last && <>Pew, {last.year}: government restrictions <b>{last.gri?.toFixed(1) ?? "–"}</b>, social hostilities <b>{last.shi?.toFixed(1) ?? "–"}</b> (0-10). </>}
        {mix && <>Religious mix {mix.year}: <b>{mix.value.toFixed(2)}</b> (0 one religion, near 1 many of similar size).</>}</p>}
      <p className="caption">Conflicts from UCDP/PRIO (25+ battle deaths a year){d.relac_loaded ? "; religious marks from RELAC, 1975-2015" : "; religious marks need the RELAC file (Data status)"}.{" "}
        <Link href={`/religion?tab=links`}>How religion lines up with fighting elsewhere</Link></p>
    </div>
  );
}
