"use client";

// A refined fuel's balance on its sector stage (JODI Oil, tonnes a year): the chosen country's
// refinery output, use, imports and exports over the years, and the world's biggest users,
// importers and exporters.

import { useCallback } from "react";
import EChart from "@/components/EChart";
import type { SectorStage } from "@/lib/api";
import { amount, yearLines } from "@/lib/sectors";

const PARTS = [["output", "Made in its refineries"], ["use", "Used"], ["imports", "Imported"], ["exports", "Exported"]] as const;

export default function FuelBalance({ st }: { st: SectorStage }) {
  const f = st.fuel!;
  const c = f.country;
  const chart = useCallback(() => yearLines(PARTS.filter(([k]) => c.series[k]?.length).map(([k, name]) => ({ name, points: c.series[k] })), "tonnes"), [c]);
  const any = PARTS.some(([k]) => c.series[k]?.length);
  const latest = (k: (typeof PARTS)[number][0]) => c.series[k]?.at(-1);
  const top = (label: string, m: typeof f.use) => m ? (
    <div>
      <h4>{label}, {m.year}</h4>
      <ol className="small" style={{ margin: 0, paddingLeft: 20 }}>
        {m.rows.slice(0, 10).map((r) => <li key={r.entity_id} className={r.entity_id === c.entity_id ? "selected" : ""}>{r.name}: {amount(r.value, "tonnes")}</li>)}
      </ol>
    </div>
  ) : null;
  return (
    <div className="card" id="fuel">
      <h3>{st.name}: made, used, bought and sold</h3>
      {any ? (
        <>
          <p className="small">{c.name}{PARTS.filter(([k]) => latest(k)).map(([k, name]) => ` · ${name.toLowerCase()} ${amount(latest(k)![1], "tonnes")} (${latest(k)![0]})`).join("")}.
            {!latest("output") && latest("use") ? " It has no refinery making this fuel, so all of it is imported." : ""}</p>
          <EChart option={chart} height={240} label={`${c.name}: ${st.name.toLowerCase()} balance`} />
        </>
      ) : <p className="muted small">No yearly figures for {c.name} in JODI Oil.</p>}
      <div className="cards-3" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12, marginTop: 8 }}>
        {top("Biggest users", f.use)}{top("Biggest importers", f.imports)}{top("Biggest exporters", f.exports)}
      </div>
      <p className="caption">Tonnes a year, summed from monthly reports to JODI Oil; only whole years are shown. The trade codes count every fuel together, so this is where one fuel at a time comes from.</p>
    </div>
  );
}
