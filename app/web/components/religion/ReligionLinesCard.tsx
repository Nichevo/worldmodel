"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { openAsk } from "@/lib/ai";
import { api, type RelScanFigure } from "@/lib/api";

// "Religion lines up with this" on a figure's page: each religion measure against this figure across countries
// (the last ten years), plain and after income, temperature and region, from the Religion page's scan.
const sign = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(2)}`);
const pos = (v: number) => `${50 + Math.max(-1, Math.min(1, v)) * 50}%`;
const SKIP = /^(rel_|wvs_religion|pew_gov_restrictions|pew_social_hostilities|relac_)/;

export default function ReligionLinesCard({ indicator }: { indicator: string }) {
  const [d, setD] = useState<RelScanFigure | null>(null);
  useEffect(() => {
    if (SKIP.test(indicator)) return;
    let live = true;
    api.religionScanFigure(indicator).then((x) => live && setD(x)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [indicator]);
  if (!d) return null;
  if (!d.rows.length) {
    return d.note ? <section className="card"><h3>Religion lines up with this</h3><p className="small muted">{d.note}</p></section> : null;
  }
  const real = d.rows.filter((r) => ["holds", "appears", "flips"].includes(r.status));
  const few = d.rows.filter((r) => r.status === "few");
  const words = d.factors.map((f) => f.name.toLowerCase()).join(", ");
  return (
    <section className="card">
      <div className="card-head">
        <h3>Religion lines up with this</h3>
        <CardAsk onAsk={() => openAsk({ title: `Religion and ${d.indicator.name}`, parts: [{ key: "data", kind: "data", label: `Links before and after ${words}`,
          text: d.rows.map((r) => `${r.name}: before ${sign(r.raw)}, after ${sign(r.after)} (90% ${sign(r.lo)} to ${sign(r.hi)}), ${r.grade}, ${r.n} countries`).join("\n") }] })} />
      </div>
      <p className="small muted">Across countries, {d.lo}-{d.hi}, after {words}.{real.length ? "" : " No religion measure lines up with it once these are held level."}
        {few.length ? ` ${few.map((r) => r.name.split(" (")[0]).join(", ")}: a link that rests on a few countries.` : ""}</p>
      <div style={{ display: "grid", gap: 5, maxWidth: 640 }}>
        {(real.length ? real : d.rows.slice(0, 3)).map((r) => {
          const b = r.after ?? 0;
          return (
            <div key={r.measure} style={{ display: "grid", gridTemplateColumns: "minmax(0,13em) minmax(0,1fr) 7em", gap: 8, alignItems: "center", fontSize: "0.85rem" }}>
              <Link href={`/religion?tab=links&measure=${encodeURIComponent(r.measure)}&outcome=${encodeURIComponent(indicator)}&lo=${d.lo}&hi=${d.hi}`}>{r.name.split(" (")[0]}</Link>
              <div style={{ position: "relative", height: 16, background: "var(--surface-2)", borderRadius: 4 }}>
                <span style={{ position: "absolute", left: "50%", top: -3, bottom: -3, borderLeft: "1px solid var(--ink-2)" }} />
                <span style={{ position: "absolute", top: 3, bottom: 3, left: b < 0 ? pos(b) : "50%", width: `${Math.min(1, Math.abs(b)) * 50}%`, background: "var(--series-7)", borderRadius: 3 }} />
                {r.raw !== null && <span title={`before: ${sign(r.raw)}`} style={{ position: "absolute", top: -2, bottom: -2, left: pos(r.raw), borderLeft: "3px solid var(--ink-2)", opacity: 0.6 }} />}
              </div>
              <span style={{ textAlign: "right", fontVariantNumeric: "tabular-nums" }}>{sign(r.after)} <span className="small muted">{r.status === "chance" ? "may be chance" : r.status === "few" ? "a few countries" : r.grade}</span></span>
            </div>);
        })}
      </div>
      <p className="caption">Bar: the link left after {words} (standardised slope); grey tick: before. Allowed for testing several measures at once. A name opens the full comparison on the Religion page, and{" "}
        <Link href="/religion?tab=scan">Lines up with</Link> tests each religion measure against every figure. Patterns, not proof of cause.</p>
    </section>
  );
}
