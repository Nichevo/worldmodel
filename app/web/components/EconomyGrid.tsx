"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import { api, type EconCell, type EconGrid } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { openHistory, useHoverPreview } from "@/components/HistoryPopup";
import { Spark, changeText } from "@/components/EconomyNowCard";
import { logHistory } from "@/lib/history";
import { periodWords } from "@/lib/period";

// The World grid: every country of a set against the headline economic figures, each cell the
// newest value with the month (quarter, year) it is for, shaded against the set's middle value.
// Click a heading to sort; pick columns from the figure list. The set, columns and sort are kept
// in the address (?set=OECD&cols=cpi,rate&sort=cpi_up&show=year&q=new). Show: the latest value, or its
// change on a year ago or on the period before. Click a cell for its whole history (pop-up).
type Show = "latest" | "year" | "period";

// Which way is better for a figure: "up", "down" or a target number ("2" for inflation).
// Returns +1 when v is better than the middle value m, -1 when worse, 0 when no direction is set.
function better(good: string | null | undefined, v: number, m: number): number {
  if (!good) return 0;
  if (good === "up") return v > m ? 1 : v < m ? -1 : 0;
  if (good === "down") return v < m ? 1 : v > m ? -1 : 0;
  const t = Number(good);
  if (Number.isNaN(t)) return 0;
  const a = Math.abs(v - t), b = Math.abs(m - t);
  return a < b ? 1 : a > b ? -1 : 0;
}
function median(vs: number[]): number | null {
  if (!vs.length) return null;
  const s = [...vs].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
}

export default function EconomyGrid() {
  const router = useRouter();
  const params = useSearchParams();
  const set = params.get("set") ?? "";
  const cols = params.get("cols") ?? "";
  const sort = params.get("sort") ?? "";
  const show = (params.get("show") ?? "latest") as Show;
  const q = params.get("q") ?? "";
  const lines = params.get("lines") === "1";
  const hover = useHoverPreview();
  const [d, setD] = useState<EconGrid | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  useEffect(() => { logHistory({ kind: "page", title: "Economy: world grid", url: "/economy?tab=grid", detail: "page" }); }, []);
  useEffect(() => {
    let live = true;
    setErr(null);
    api.economyGrid({ set: set || undefined, figures: cols || undefined }).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [set, cols]);
  const go = (next: { set?: string; cols?: string; sort?: string; show?: string; q?: string; lines?: string }) => {
    const p = new URLSearchParams();
    p.set("tab", "grid");
    const v = { set, cols, sort, show: show === "latest" ? "" : show, q, lines: lines ? "1" : "", ...next };
    if (v.set) p.set("set", v.set);
    if (v.cols) p.set("cols", v.cols);
    if (v.sort) p.set("sort", v.sort);
    if (v.show && v.show !== "latest") p.set("show", v.show);
    if (v.q) p.set("q", v.q);
    if (v.lines) p.set("lines", v.lines);
    router.replace(`/economy${p.toString() ? `?${p}` : ""}`, { scroll: false });
  };
  // The number a cell shows: the value, or its change on a year ago / the period before.
  const shown = useCallback((x: EconCell | undefined): number | null => {
    if (!x || x.stale) return null;
    if (show === "year") return x.change_year ?? null;
    if (show === "period") return x.change ?? null;
    return x.value;
  }, [show]);
  const mid = useMemo(() => Object.fromEntries((d?.columns ?? []).map((c) =>
    [c.id, median((d?.rows ?? []).map((r) => shown(r.cells[c.id])).filter((x): x is number => x != null))])), [d, shown]);
  const rows = useMemo(() => {
    const words = q.trim().toLowerCase();
    const out = (d?.rows ?? []).filter((r) => !words || r.name.toLowerCase().includes(words) || r.entity_id.toLowerCase() === words);
    const [col, dir] = sort.split("_");
    if (col && col !== "name") {
      out.sort((a, b) => {
        const x = shown(a.cells[col]), y = shown(b.cells[col]);
        if (x == null) return 1;
        if (y == null) return -1;
        return dir === "up" ? x - y : y - x;
      });
    } else if (col === "name") out.sort((a, b) => a.name.localeCompare(b.name));
    return out;
  }, [d, sort, q, shown]);

  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const shownIds = d.columns.map((c) => c.id);
  // Shading: where a figure has a better direction, blue is better and orange worse than the set's
  // middle value (in change mode, better = moving the good way); otherwise blue above, orange below.
  const shade = (c: EconGrid["columns"][number], v: number) => {
    const m = show === "latest" ? mid[c.id] : 0;
    if (m == null) return undefined;
    const rel = (v - m) / (Math.abs(mid[c.id] ?? 0) + 3);
    const a = Math.min(0.3, Math.abs(rel) * 0.25);
    const good = show !== "latest" && c.good && !["up", "down"].includes(c.good) ? null : c.good;
    const b = better(good, v, m);
    const blue = b !== 0 ? b > 0 : rel > 0;
    return `rgba(${blue ? "31,95,191" : "214,120,40"},${a.toFixed(2)})`;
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
    <Grid>
      <div className="row" style={{ alignItems: "flex-start" }}>
        <p className="ink-2" style={{ maxWidth: 860, margin: 0 }}>
          Every country&apos;s newest figures side by side: monthly where published, quarterly or yearly otherwise, with the period in small
          type. Shaded against the set&apos;s middle value (blue above, orange below). A country&apos;s full list, with charts, is the Economy now card on its
          page. <Help note="economy_grid" />
        </p>
        <span className="spacer" />
        <AskButton title="Economy now: world grid" parts={() => [{ key: "grid", kind: "data", label: "World grid",
          text: ["Country," + d.columns.map((c) => c.label).join(","), ...rows.map((r) => [r.name, ...d.columns.map((c) => {
            const x = r.cells[c.id]; return x && !x.stale ? `${x.value} (${x.period})` : ""; })].join(","))].join("\n") }]} />
      </div>
      <div className="chips-row" role="group" aria-label="Countries">
        {d.sets.map((s) => (
          <button key={s} className={`chip${(set || d.set) === s ? " on" : ""}`} onClick={() => go({ set: s })}>{s}</button>
        ))}
        <span style={{ flex: 1 }} />
        <button className="small" onClick={() => setAdding(!adding)}>{adding ? "Done" : "Columns…"}</button>
      </div>
      <div className="chips-row" style={{ alignItems: "center" }}>
        <span className="small muted">Show</span>
        <span className="seg small" role="group" aria-label="Show">
          {([["latest", "Latest"], ["year", "Change on a year ago"], ["period", "Change on the period before"]] as [Show, string][]).map(([k, l]) => (
            <button key={k} className={show === k ? "on" : ""} aria-pressed={show === k} onClick={() => go({ show: k })}>{l}</button>))}
        </span>
        <label className="small"><input type="checkbox" checked={lines} onChange={(e) => go({ lines: e.target.checked ? "1" : "" })} /> Small lines</label>
        <input type="search" className="small" placeholder="Find a country" value={q} aria-label="Find a country"
          onChange={(e) => go({ q: e.target.value })} style={{ width: 180 }} />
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
      <div className="card econ-grid" style={{ overflow: "auto", padding: 0, maxHeight: "75vh" }}>
        <table className="summary-table" style={{ minWidth: 900 }}>
          <thead>
            <tr>
              <th className="sticky-col">{head("name", "Country")}</th>
              {d.columns.map((c) => <th key={c.id} className="num" title={c.good ? `Better: ${c.good === "up" ? "higher" : c.good === "down" ? "lower" : `nearer ${c.good}`}` : undefined}>{head(c.id, c.label)}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.entity_id}>
                <td className="sticky-col"><Link href={`/entity/${r.entity_id}#economy-now`}>{r.name}</Link></td>
                {d.columns.map((c) => {
                  const x = r.cells[c.id];
                  if (!x || x.stale) return <td key={c.id} className="num muted" title={x ? `Only an old figure (${periodWords(x.period)})` : "No figure"}>–</td>;
                  const v = shown(x);
                  const latest = formatValue(x.value, c.unit, c.decimals ?? 1);
                  const open = () => openHistory({ indicator: x.indicator_id, entity: r.entity_id, name: r.name, label: c.label,
                    unit: c.unit, decimals: c.decimals, source: x.source, good: c.good });
                  return (
                    <td key={c.id} className="num" style={{ background: v == null ? undefined : shade(c, v), cursor: "pointer" }}
                      onClick={open} {...hover.bind(x.spark ?? [], `${r.name}, ${c.label}`)}>
                      <button className="link" style={{ color: "inherit" }} onClick={(e) => { e.stopPropagation(); open(); }}
                        aria-label={`${c.label}, ${r.name}: history`}>
                        <b>{show === "latest" ? latest : v == null ? "–" : changeText({ ...c, change: v, change_kind: c.change_kind })}</b>
                      </button>
                      <div className="small" style={{ opacity: 0.8 }}>{show === "latest" ? periodWords(x.period) : `${latest}, ${periodWords(x.period)}`}</div>
                      {lines && x.spark && <Spark points={x.spark} width={96} height={22} />}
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
        the IMF and World Bank yearly figures, and the other free sources listed in Settings › Outlook; each country&apos;s cell uses the first
        that has a figure from the last three years. Click a cell for its whole history. What comes out next is in{" "}
        <Link href="/outlook?tab=calendar">Forecasts &gt; Release calendar</Link>.
      </p>
      {hover.el}
    </Grid>
  );
}
