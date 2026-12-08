"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import Help from "@/components/Help";
import { api, type EconGrid } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { periodWords } from "@/lib/period";

// The World grid: every country of a set against the headline economic figures, each cell the
// newest value with the month (quarter, year) it is for, shaded against the set's middle value.
// Click a heading to sort; pick columns from the figure list. The set, columns and sort are kept
// in the address (?set=OECD&cols=cpi,rate&sort=cpi_up).
function median(vs: number[]): number | null {
  if (!vs.length) return null;
  const s = [...vs].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
}

function EconomyPage() {
  const router = useRouter();
  const params = useSearchParams();
  const set = params.get("set") ?? "";
  const cols = params.get("cols") ?? "";
  const sort = params.get("sort") ?? "";
  const [d, setD] = useState<EconGrid | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  useEffect(() => { logHistory({ kind: "page", title: "Economy now: world grid", url: "/economy", detail: "page" }); }, []);
  useEffect(() => {
    let live = true;
    setErr(null);
    api.economyGrid({ set: set || undefined, figures: cols || undefined }).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [set, cols]);
  const go = (next: { set?: string; cols?: string; sort?: string }) => {
    const p = new URLSearchParams();
    const v = { set, cols, sort, ...next };
    if (v.set) p.set("set", v.set);
    if (v.cols) p.set("cols", v.cols);
    if (v.sort) p.set("sort", v.sort);
    router.replace(`/economy${p.toString() ? `?${p}` : ""}`, { scroll: false });
  };
  const mid = useMemo(() => Object.fromEntries((d?.columns ?? []).map((c) =>
    [c.id, median((d?.rows ?? []).map((r) => r.cells[c.id]).filter((x) => x && !x.stale).map((x) => x!.value))])), [d]);
  const rows = useMemo(() => {
    const out = [...(d?.rows ?? [])];
    const [col, dir] = sort.split("_");
    if (col && col !== "name") {
      out.sort((a, b) => {
        const x = a.cells[col], y = b.cells[col];
        if (!x) return 1;
        if (!y) return -1;
        return dir === "up" ? x.value - y.value : y.value - x.value;
      });
    } else if (col === "name") out.sort((a, b) => a.name.localeCompare(b.name));
    return out;
  }, [d, sort]);

  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const shownIds = d.columns.map((c) => c.id);
  const shade = (id: string, v: number) => {
    const m = mid[id];
    if (m == null) return undefined;
    const rel = (v - m) / (Math.abs(m) + 3);
    const a = Math.min(0.3, Math.abs(rel) * 0.25);
    return rel > 0 ? `rgba(31,95,191,${a.toFixed(2)})` : `rgba(214,120,40,${a.toFixed(2)})`;
  };
  const head = (id: string, label: string) => {
    const [col, dir] = sort.split("_");
    const on = col === id;
    return (
      <button className="link" onClick={() => go({ sort: on && dir !== "up" ? `${id}_up` : id })}
        title="Sort; click again to turn round">{label}{on ? (dir === "up" ? " ▲" : " ▼") : ""}</button>
    );
  };

  return (
    <div className="grid">
      <div className="title-row">
        <h1>Economy now <Help note="economy_grid" /></h1>
        <AskButton title="Economy now: world grid" parts={() => [{ key: "grid", kind: "data", label: "World grid",
          text: ["Country," + d.columns.map((c) => c.label).join(","), ...rows.map((r) => [r.name, ...d.columns.map((c) => {
            const x = r.cells[c.id]; return x && !x.stale ? `${x.value} (${x.period})` : ""; })].join(","))].join("\n") }]} />
      </div>
      <p className="ink-2" style={{ maxWidth: 860 }}>
        Every country&apos;s newest figures side by side: monthly where published, quarterly or yearly otherwise, with the period in small
        type. Shaded against the set&apos;s middle value (blue above, orange below). A country&apos;s full list, with charts, is the Economy now card on its page.
      </p>
      <div className="chips-row" role="group" aria-label="Countries">
        {d.sets.map((s) => (
          <button key={s} className={`chip${(set || d.set) === s ? " on" : ""}`} onClick={() => go({ set: s })}>{s}</button>
        ))}
        <span style={{ flex: 1 }} />
        <button className="small" onClick={() => setAdding(!adding)}>{adding ? "Done" : "Columns…"}</button>
      </div>
      {adding && (
        <div className="card" style={{ marginBottom: 8 }}>
          <p className="small muted" style={{ marginTop: 0 }}>Tick the figures to show as columns.</p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "4px 16px" }}>
            {d.figures.map((f) => (
              <label key={f.id} className="small" style={{ minWidth: 260 }}>
                <input type="checkbox" checked={shownIds.includes(f.id)}
                  onChange={(e) => go({ cols: (e.target.checked ? [...shownIds, f.id] : shownIds.filter((x) => x !== f.id)).join(",") })} />
                {" "}{f.label} <span className="muted">({f.group})</span>
              </label>
            ))}
          </div>
        </div>
      )}
      <div className="card" style={{ overflowX: "auto", padding: 0 }}>
        <table className="summary-table" style={{ minWidth: 900 }}>
          <thead>
            <tr>
              <th>{head("name", "Country")}</th>
              {d.columns.map((c) => <th key={c.id} className="num">{head(c.id, c.label)}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.entity_id}>
                <td><Link href={`/entity/${r.entity_id}#economy-now`}>{r.name}</Link></td>
                {d.columns.map((c) => {
                  const x = r.cells[c.id];
                  if (!x || x.stale) return <td key={c.id} className="num muted" title={x ? `Only an old figure (${periodWords(x.period)})` : "No figure"}>–</td>;
                  return (
                    <td key={c.id} className="num" style={{ background: shade(c.id, x.value) }}>
                      <Link href={`/indicator/${x.indicator_id}?entities=${r.entity_id}`} style={{ color: "inherit" }}>
                        <b>{formatValue(x.value, c.unit, c.decimals ?? 1)}</b>
                      </Link>
                      <div className="small muted">{periodWords(x.period)}</div>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="caption">
        {rows.length} countries. Sources: OECD key short-term indicators and confidence surveys, World Bank Global Economic Monitor, BIS, then
        the IMF and World Bank yearly figures; each country&apos;s cell uses the first that has a figure from the last three years. The release
        calendar is on the <Link href="/outlook?tab=calendar">Outlook</Link> page.
      </p>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><EconomyPage /></Suspense>;
}
