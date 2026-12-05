"use client";

// The Compare tab on the Sectors page: up to four pinned sectors side by side.

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type SectorDetail } from "@/lib/api";
import { money } from "@/lib/sectors";
import { pinnedSectors, togglePin, type SectorRef } from "@/lib/sectorNav";

export default function SectorCompare() {
  const [pins, setPins] = useState<SectorRef[]>([]);
  const [ds, setDs] = useState<Record<string, SectorDetail>>({});
  useEffect(() => {
    const load = () => setPins(pinnedSectors());
    load();
    window.addEventListener("wm-sectors", load);
    return () => window.removeEventListener("wm-sectors", load);
  }, []);
  useEffect(() => {
    pins.filter((p) => !ds[p.id]).forEach((p) => api.sector(p.id).then((d) => setDs((o) => ({ ...o, [p.id]: d }))).catch(() => undefined));
  }, [pins, ds]);
  if (!pins.length) return <div className="card"><p>Pin sectors with <b>☆ Pin to compare</b> at the top of any sector page (up to four), and they show here side by side.</p></div>;
  const cols = pins.map((p) => ({ p, d: ds[p.id] }));
  const lead = (d?: SectorDetail) => {
    const st = d?.stages.find((s) => s.production?.rows.length) ?? d?.stages[0];
    const r = st?.production?.rows[0];
    return r ? `${r.name} ${Math.round(r.share ?? 0)}% (${st!.name.toLowerCase()}, ${st!.production!.year})` : "–";
  };
  const trade = (d?: SectorDetail) => {
    const st = d?.stages.reduce<SectorDetail["stages"][number] | undefined>((a, s) => ((s.exports?.total.at(-1)?.[1] ?? 0) > (a?.exports?.total.at(-1)?.[1] ?? 0) ? s : a), undefined);
    const v = st?.exports?.total.at(-1);
    return v ? `${money(v[1])} (${st!.name.toLowerCase()}, ${v[0]})` : "–";
  };
  const rows: [string, (d?: SectorDetail) => React.ReactNode][] = [
    ["What it is", (d) => d?.explain?.what ?? d?.feeds ?? "–"],
    ["Biggest maker", lead],
    ["World trade, biggest stage", trade],
    ["Who controls it", (d) => d?.explain?.who ?? "–"],
    ["New Zealand", (d) => d?.explain?.nz ?? "–"],
    ["Ways of making it", (d) => d ? `${d.routes.reduce((n, r) => n + r.list.length, 0)} in use, ${d.routes.reduce((n, r) => n + (r.research?.length ?? 0), 0)} being researched` : "–"],
    ["Biggest what-if", (d) => { const w = d?.explain?.whatif.find((x) => x.level === "high") ?? d?.explain?.whatif[0]; return w ? w.title : "–"; }],
    ["Emissions", (d) => d?.explain?.emissions ?? "–"],
    ["Jobs", (d) => d?.explain?.jobs ?? "–"],
  ];
  return (
    <div className="card">
      <table className="small sx-compare">
        <thead><tr><th />{cols.map(({ p }) => <th key={p.id}><Link href={`/sectors/${p.id}`}>{p.name}</Link>{" "}
          <button className="link small" onClick={() => togglePin(p)} aria-label={`Unpin ${p.name}`}>×</button></th>)}</tr></thead>
        <tbody>{rows.map(([label, f]) => <tr key={label}><th>{label}</th>{cols.map(({ p, d }) => <td key={p.id}>{d ? f(d) : "Loading…"}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
