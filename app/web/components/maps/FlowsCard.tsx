"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { big, mapx, type FlowCardRow } from "@/lib/mapextra";

// Country page: the top five in and out for each kind of flow the app holds, each linking to the Flows map.
export default function FlowsCard({ entity, name }: { entity: string; name: string }) {
  const [rows, setRows] = useState<FlowCardRow[] | null>(null);
  useEffect(() => { mapx.card(entity).then((r) => setRows(r.kinds)).catch(() => setRows([])); }, [entity]);
  if (!rows?.length) return null;
  return (
    <div className="card">
      <div className="card-head"><h3>Flows in and out of {name}</h3><Link className="small" href={`/flows?e=${entity}`}>On the map</Link></div>
      <div className="since-table"><table className="summary-table small">
        <thead><tr><th>Kind</th><th>Coming in (top 5)</th><th>Going out (top 5)</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.kind}><td><Link href={`/flows?e=${entity}&kind=${r.kind}`}>{r.name}</Link><div className="muted">{r.unit}</div></td>
            {(["in", "out"] as const).map((d) => (
              <td key={d}>{r[d] ? <>{r[d]!.top.map((t, i) => <span key={t.entity_id}>{i ? ", " : ""}{t.name} {big(t.value)}</span>)}
                <div className="muted">{big(r[d]!.total)} in all{r[d]!.year ? `, ${r.kind === "arms" ? `${r[d]!.year! - 4}–${r[d]!.year}` : r[d]!.year}` : ""}</div></>
                : <span className="muted">–</span>}</td>))}
          </tr>))}</tbody>
      </table></div>
    </div>
  );
}
