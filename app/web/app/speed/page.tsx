"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Grid from "@/components/Grid";
import { api, type ApiProcesses, type SpeedInside, type SpeedKind, type SpeedRow, type SpeedSummary, type SpeedSweep, type SpeedSweepRow, type SpeedSweepStatus } from "@/lib/api";
import { LAYER_STYLE } from "@/lib/layers";
import { PAGES } from "@/lib/pagesList";
import type { SpeedWindow } from "@/lib/speed";
import { MAP_LAYERS } from "@/lib/workspace";

// Speed: the slowest API calls, pages and map layers on this PC, timed as you use the app
// (worldmodel_api/speed.py, lib/speed.ts), with a guess at why each is slow, a look inside one call,
// and sweeps that time everything one after another.

type Tab = "slowest" | "api" | "page" | "layer" | "sweeps" | "processes";
const TABS: [Tab, string][] = [["slowest", "Slowest"], ["api", "API calls"], ["page", "Pages"], ["layer", "Map layers"], ["sweeps", "Sweeps"], ["processes", "Processes"]];
const KIND_NAME: Record<SpeedKind, string> = { api: "API call", page: "Page", layer: "Map layer" };

const secs = (ms: number | null | undefined) => (ms == null ? "" : ms >= 10_000 ? `${(ms / 1000).toFixed(0)} s` : ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`);
const layerName = (id: string) => MAP_LAYERS.find((m) => m.id === id)?.label ?? LAYER_STYLE[id]?.legend ?? id;
// A layer sweep's rows are "<layer id> · <view> · <step>" (or "set:<name> · <view>"); a plain row is the layer id.
const shownLayer = (name: string) => {
  const [id, ...rest] = name.split(" · ");
  return [id.startsWith("set:") ? `Set: ${id.slice(4)}` : layerName(id), ...rest].join(" · ");
};
const shown = (kind: SpeedKind, name: string) => (kind === "layer" ? shownLayer(name) : name.replace(/^\/api\/v1/, ""));

function Trend({ points, slow }: { points: [string, number][]; slow: number }) {
  if (points.length < 2) return null;
  const w = 80, h = 20, max = Math.max(...points.map((p) => p[1]), 1);
  const d = points.map((p, i) => `${i ? "L" : "M"}${(i / (points.length - 1)) * w},${h - 2 - (p[1] / max) * (h - 4)}`).join("");
  const last = points[points.length - 1][1];
  return (
    <svg width={w} height={h} aria-label={`median by day: ${points.map((p) => `${p[0]} ${secs(p[1])}`).join(", ")}`}>
      <path d={d} fill="none" stroke={last > slow ? "var(--bad, #b3261e)" : "var(--ink-2)"} strokeWidth={1.5} />
    </svg>
  );
}

function Change({ r }: { r: SpeedRow }) {
  if (!r.median_before_ms) return null;
  const ratio = r.median_ms / r.median_before_ms;
  if (ratio > 1.5 && r.median_ms - r.median_before_ms > 300) return <span className="error small"> {ratio.toFixed(1)}× slower</span>;
  if (ratio < 0.67 && r.median_before_ms - r.median_ms > 300) return <span className="small" style={{ color: "var(--good, #2e7d4f)" }}> {(1 / ratio).toFixed(1)}× quicker</span>;
  return null;
}

function Bar({ ms, cap, slow }: { ms: number; cap: number; slow: number }) {
  const colour = ms > slow ? "var(--bad, #b3261e)" : ms > slow / 2 ? "var(--warn, #b7791f)" : "var(--good, #2e7d4f)";
  return (
    <div style={{ background: "var(--surface-2)", borderRadius: 3, height: 10, minWidth: 80 }}>
      <div style={{ width: `${Math.min(100, (ms / Math.max(cap, 1)) * 100)}%`, background: colour, height: "100%", borderRadius: 3 }} />
    </div>
  );
}

function Inside({ path, process, close }: { path: string; process?: string; close: () => void }) {
  const [d, setD] = useState<SpeedInside | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setD(null); setErr(null);
    api.speedInside(path, process).then(setD).catch((e) => setErr(String((e as Error).message ?? e)));
  }, [path, process]);
  const total = d?.ms ?? 1;
  return (
    <div className="card" role="region" aria-label="Look inside">
      <div className="card-head">
        <h2 style={{ margin: 0 }}>{path.replace(/^\/api\/v1/, "")}{process && process !== "keeper" && <span className="small muted"> in {process}</span>}</h2>
        <span>{d && <b className={d.ms > 2000 ? "error" : ""}>{secs(d.ms)}</b>} <button onClick={close}>Close</button></span>
      </div>
      {!d && !err && <p className="muted">Running it again with a tracer on…</p>}
      {err && <p className="error">{err}</p>}
      {d && (
        <>
          <p style={{ borderLeft: "4px solid var(--accent)", padding: "6px 10px", background: "var(--surface-2)" }}>{d.verdict}</p>
          {d.parts && (
            <table className="summary-table" style={{ width: "100%" }}>
              <tbody>{d.parts.map((p, i) => (
                <tr key={i}><td className="small" style={{ fontFamily: "var(--mono, monospace)" }}>{p.what}</td>
                  <td style={{ width: "40%" }}><Bar ms={p.ms} cap={total} slow={total / 2} /></td><td className="num nowrap">{secs(p.ms)}</td></tr>))}</tbody>
            </table>
          )}
          {!!d.top_queries?.length && (
            <details><summary>Warehouse queries ({d.queries}, {secs(d.q_ms)})</summary>
              <div className="table-scroll"><table className="summary-table">
                <thead><tr><th className="num">Times</th><th className="num">Time</th><th>Query</th></tr></thead>
                <tbody>{d.top_queries.map((q, i) => (
                  <tr key={i}><td className="num">{q.n}</td><td className="num nowrap">{secs(q.ms)}</td><td className="small" style={{ fontFamily: "var(--mono, monospace)" }}>{q.sql}</td></tr>))}</tbody>
              </table></div>
            </details>
          )}
          {!!d.functions?.length && (
            <details><summary>Python functions taking the most time</summary>
              <div className="table-scroll"><table className="summary-table">
                <thead><tr><th>Function</th><th className="num">Own time</th><th className="num">With what it calls</th><th className="num">Calls</th></tr></thead>
                <tbody>{d.functions.map((f, i) => (
                  <tr key={i}><td className="small" style={{ fontFamily: "var(--mono, monospace)" }}>{f.fn} <span className="muted">line {f.line}</span></td>
                    <td className="num">{secs(f.own_ms)}</td><td className="num">{secs(f.cum_ms)}</td><td className="num">{f.calls.toLocaleString()}</td></tr>))}</tbody>
              </table></div>
            </details>
          )}
          {d.saved && <p className="small muted">Saved as {d.saved}, to share as it is.</p>}
        </>
      )}
    </div>
  );
}

function Table({ kind, rows, slowMs, look, limit }: { kind: SpeedKind; rows: SpeedRow[]; slowMs: number; look: (p: string) => void; limit?: number }) {
  const [filter, setFilter] = useState("");
  const [onlySlow, setOnlySlow] = useState(false);
  const list = rows.filter((r) => (!onlySlow || r.median_ms > slowMs || r.slow > 0) && (!filter || shown(kind, r.name).toLowerCase().includes(filter.toLowerCase())));
  const cut = limit ? list.slice(0, limit) : list;
  const cap = Math.max(...cut.map((r) => r.median_ms), slowMs);
  if (!rows.length) return <p className="muted small">Nothing timed yet. Use the app for a while, or run Time everything.</p>;
  return (
    <>
      {!limit && (
        <div className="controls">
          <input id={`speed-filter-${kind}`} placeholder="Filter" value={filter} onChange={(e) => setFilter(e.target.value)} />
          <label className="small"><input type="checkbox" checked={onlySlow} onChange={(e) => setOnlySlow(e.target.checked)} /> Only slow ones</label>
          <span className="small muted">{list.length.toLocaleString()} of {rows.length.toLocaleString()}</span>
        </div>
      )}
      <div className="table-scroll"><table className="summary-table" style={{ width: "100%" }}>
        <thead><tr><th>{KIND_NAME[kind]}</th><th className="num">Median</th><th></th><th className="num">Slowest</th><th className="num">Times</th>
          {kind === "api" && <th className="num">Queries</th>}{kind === "page" && <th className="num">Calls</th>}{kind === "layer" && <th className="num">Data</th>}
          <th>Last days</th><th>Why slow (best guess)</th>{kind === "api" && <th></th>}</tr></thead>
        <tbody>{cut.map((r) => (
          <tr key={r.name}>
            <td className="small" style={{ fontFamily: kind === "api" ? "var(--mono, monospace)" : undefined }}>
              {kind === "page" ? <Link href={r.name}>{r.name}</Link> : shown(kind, r.name)}{r.errors ? <span className="error small"> {r.errors} failed</span> : null}
              {r.by && Object.keys(r.by).some((w) => w !== "keeper") && <span className="muted"> answered by {Object.entries(r.by).map(([w, n]) => `${w} ${n.toLocaleString()}×`).join(", ")}</span>}</td>
            <td className={`num nowrap ${r.median_ms > slowMs ? "error" : ""}`}>{secs(r.median_ms)}<Change r={r} /></td>
            <td style={{ width: 90 }}><Bar ms={r.median_ms} cap={cap} slow={slowMs} /></td>
            <td className="num nowrap">{secs(r.max_ms)}</td>
            <td className="num">{r.n.toLocaleString()}</td>
            {kind === "api" && <td className="num" title={r.repeat > 1 ? `the same query up to ${r.repeat} times in one call` : undefined}>{r.queries}{r.repeat >= 25 ? <span className="error"> ({r.repeat}× one)</span> : null}</td>}
            {kind === "page" && <td className="num">{r.calls}</td>}
            {kind === "layer" && <td className="num nowrap">{secs(r.data_ms)}</td>}
            <td><Trend points={r.trend} slow={slowMs} /></td>
            <td className="small">{r.why}</td>
            {kind === "api" && <td>{!r.name.includes("{") && !r.name.includes(" ") && <button className="small" onClick={() => look(r.name)}>Look inside</button>}</td>}
          </tr>))}</tbody>
      </table></div>
    </>
  );
}

// ------------------------------------------------------------------ sweeps in the browser
function sweepTargets(s: SpeedSummary | null): { pages: string[]; layers: { id: string; letter: string }[] } {
  const visited = (s?.kinds.page ?? []).map((r) => r.name).filter((n) => n.startsWith("/") && !n.startsWith("/speed"));
  const pages = [...new Set([...PAGES.filter((p) => p !== "/speed"), ...visited])];
  const layers = MAP_LAYERS.filter((m) => !m.made && LAYER_STYLE[m.id] && LAYER_STYLE[m.id].fetch !== "live").map((m) => ({ id: m.id, letter: m.letter }));
  return { pages, layers };
}

async function timeInFrame(frame: HTMLIFrameElement, url: string, layer: string | null, stopped: () => boolean): Promise<SpeedSweepRow> {
  const start = Date.now();
  let loadedAt = 0;
  const loaded = new Promise<void>((res) => { frame.onload = () => { loadedAt = Date.now(); res(); }; });
  frame.src = url + (url.includes("?") ? "&" : "?") + "speedsweep=1";
  const cap = layer ? 60_000 : 90_000;
  await Promise.race([loaded, new Promise((r) => setTimeout(r, cap))]);
  for (;;) {
    await new Promise((r) => setTimeout(r, 250));
    const w = (frame.contentWindow as unknown as { __wmSpeed?: SpeedWindow } | null)?.__wmSpeed;
    const now = Date.now();
    if (stopped()) return { kind: layer ? "layer" : "page", name: layer ?? url, ms: now - start, status: 0, error: "stopped" };
    if (now - start > cap) return { kind: layer ? "layer" : "page", name: layer ?? url, ms: now - start, status: 0, error: `not done in ${cap / 1000} s` };
    if (!w || !loadedAt) continue;
    if (layer) {
      const got = w.layers[layer];
      if (got) return { kind: "layer", name: layer, ms: got.ms, data_ms: got.data_ms, status: got.ok ? 200 : 500, error: got.ok ? null : "the layer failed" };
      continue;
    }
    if (w.pending === 0 && now - Math.max(w.lastEnd, loadedAt) > 1500) {
      const end = w.calls ? Math.max(w.lastEnd, loadedAt) : loadedAt;
      return { kind: "page", name: url, ms: end - start, calls: w.calls, status: 200 };
    }
  }
}

// ------------------------------------------------------------------ Time map layers (speed.bat --layers)
// Opens the map once per view in the hidden frame, opens its Layers panel, then ticks every layer on
// (first time on this page), off, and on again, one layer at a time, reading lib/speed.ts's timings
// from the frame and the bytes its API calls fetched. Then a few sets of layers ticked together.
const LAYER_VIEWS: { key: string; at: string; label: string }[] = [
  { key: "world", at: "170,-5,1.6", label: "World" },
  { key: "region", at: "160,-35,3.6", label: "Region (NZ and Australia)" },
  { key: "small", at: "174.76,-36.86,10", label: "Small area (Auckland)" },
];
const LAYER_SETS: [string, string[]][] = [
  ["hazards", ["earthquakes", "fires_now", "heat_now", "coral_alerts", "storms_active", "disaster_events", "air_now"]],
  ["big dots", ["hospitals", "power_plants", "mines", "universities", "airports", "ports_all", "companies"]],
  ["transport", ["transit_lines", "transit_stations", "routes_flown", "live_ships", "railways", "shipping_lanes"]],
];
const LAYER_CAP_MS = 45_000;
type FrameWin = Window & { __wmSpeed?: SpeedWindow };
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

function layerTargets(filter: string) {
  const f = filter.trim().toLowerCase();
  return MAP_LAYERS.filter((m) => !m.made && LAYER_STYLE[m.id])
    .filter((m) => !f || m.id.includes(f) || m.label.toLowerCase().includes(f))
    .map((m) => ({ id: m.id, letter: m.letter }));
}

/** Bytes the frame's API calls fetched since t0 (the frame's own clock). */
function apiBytes(w: FrameWin, t0: number): number {
  let n = 0;
  for (const e of w.performance.getEntriesByType("resource") as PerformanceResourceTiming[]) {
    if (e.startTime >= t0 && e.name.includes("/api/")) n += e.transferSize || e.encodedBodySize || 0;
  }
  return n;
}

async function openMap(frame: HTMLIFrameElement, at: string, stopped: () => boolean): Promise<FrameWin | null> {
  const loaded = new Promise<void>((res) => { frame.onload = () => res(); });
  frame.src = `/?l=1&p=map.none.........&at=${at}&speedsweep=1`;
  await Promise.race([loaded, pause(90_000)]);
  // The map's own panel: open its Layers panel and every group in it.
  for (let i = 0; i < 120 && !stopped(); i++) {
    await pause(500);
    const w = frame.contentWindow as FrameWin | null;
    const doc = frame.contentDocument;
    if (!w || !doc || !w.__wmSpeed) continue;
    const btn = doc.querySelector<HTMLButtonElement>("button.layers-btn");
    if (!btn) continue;
    if (btn.getAttribute("aria-pressed") !== "true") { btn.click(); continue; }
    const heads = doc.querySelectorAll<HTMLButtonElement>('button.lp-group-head[aria-expanded="false"]');
    if (heads.length) { heads.forEach((h) => h.click()); continue; }
    // Anything the opening map turned on goes off first.
    doc.querySelectorAll<HTMLInputElement>('input[id^="lp-p0-"]:checked').forEach((c) => c.click());
    await pause(2000); // the map settles after opening
    try { w.performance.setResourceTimingBufferSize(20000); } catch { /* old browser */ }
    return w;
  }
  return null;
}

const box = (frame: HTMLIFrameElement, letter: string) =>
  frame.contentDocument?.getElementById(`lp-p0-${letter}`) as HTMLInputElement | null;

/** Ticks layers and waits for the map to draw each; null for one not drawn in time. */
async function tickOn(frame: HTMLIFrameElement, w: FrameWin, layers: { id: string; letter: string }[], stopped: () => boolean) {
  const sp = w.__wmSpeed!;
  for (const l of layers) delete sp.layers[l.id];
  const t0 = w.performance.now();
  const start = Date.now();
  const ticked = layers.filter((l) => { const c = box(frame, l.letter); if (!c || c.disabled || c.checked) return false; c.click(); return true; });
  while (!stopped() && Date.now() - start < LAYER_CAP_MS && ticked.some((l) => !sp.layers[l.id])) await pause(100);
  await pause(300); // the last answers' timings land
  return { got: Object.fromEntries(ticked.map((l) => [l.id, sp.layers[l.id] ?? null])), ticked, bytes: apiBytes(w, t0), wall: Date.now() - start };
}

/** Unticks layers: time from the click to the map having painted twice. */
async function tickOff(frame: HTMLIFrameElement, w: FrameWin, layers: { letter: string }[]): Promise<number> {
  const t = w.performance.now();
  for (const l of layers) { const c = box(frame, l.letter); if (c?.checked) c.click(); }
  await new Promise<void>((res) => { let n = 0; const go = () => (++n >= 2 ? res() : w.requestAnimationFrame(go)); w.requestAnimationFrame(go); setTimeout(res, 5000); });
  return w.performance.now() - t;
}

async function timeLayers(frame: HTMLIFrameElement, views: string[], filter: string, sets: boolean,
                          say: (s: string) => void, add: (rows: SpeedSweepRow[]) => Promise<void>, stopped: () => boolean) {
  const layers = layerTargets(filter);
  for (const v of LAYER_VIEWS.filter((x) => views.includes(x.key))) {
    if (stopped()) break;
    say(`${v.label}: opening the map`);
    const w = await openMap(frame, v.at, stopped);
    if (!w) { await add([{ kind: "layer", name: `map · ${v.key} · open`, ms: 0, status: 0, error: "the map or its Layers panel did not open" }]); continue; }
    const rows: SpeedSweepRow[] = [];
    for (const [i, l] of layers.entries()) {
      if (stopped()) break;
      say(`${v.label}: layer ${i + 1} of ${layers.length}, ${layerName(l.id)}`);
      const c = box(frame, l.letter);
      if (!c || c.disabled) { rows.push({ kind: "layer", name: `${l.id} · ${v.key} · first`, ms: 0, status: 0, error: c ? "not ready (no data yet)" : "not in the Layers panel" }); continue; }
      const one = (step: string, r: Awaited<ReturnType<typeof tickOn>>): SpeedSweepRow => {
        const got = r.got[l.id];
        return got ? { kind: "layer", name: `${l.id} · ${v.key} · ${step}`, ms: got.ms, data_ms: got.data_ms, features: got.features, bytes: r.bytes, status: got.ok ? 200 : 500, error: got.ok ? null : "the layer failed" }
          : { kind: "layer", name: `${l.id} · ${v.key} · ${step}`, ms: r.wall, bytes: r.bytes, status: 0, error: stopped() ? "stopped" : `not drawn in ${LAYER_CAP_MS / 1000} s` };
      };
      rows.push(one("first", await tickOn(frame, w, [l], stopped)));
      rows.push({ kind: "layer", name: `${l.id} · ${v.key} · off`, ms: Math.round(await tickOff(frame, w, [l])), status: 200 });
      if (stopped()) break;
      await pause(300);
      rows.push(one("again", await tickOn(frame, w, [l], stopped)));
      await tickOff(frame, w, [l]);
      if (rows.length >= 30) await add(rows.splice(0));
    }
    if (sets && !filter.trim()) {
      for (const [name, ids] of LAYER_SETS) {
        if (stopped()) break;
        const group = ids.map((id) => layers.find((l) => l.id === id)).filter((l): l is { id: string; letter: string } => !!l);
        if (!group.length) continue;
        say(`${v.label}: ${group.length} layers at once (${name})`);
        const r = await tickOn(frame, w, group, stopped);
        const missing = r.ticked.filter((l) => !r.got[l.id]).map((l) => layerName(l.id));
        rows.push({ kind: "layer", name: `set:${name} · ${v.key}`, ms: missing.length ? r.wall : Math.max(0, ...Object.values(r.got).map((g) => g?.ms ?? 0)),
          bytes: r.bytes, calls: r.ticked.length, status: missing.length ? 0 : 200, error: missing.length ? `not drawn in time: ${missing.join(", ")}` : null });
        await tickOff(frame, w, group);
        await pause(500);
      }
    }
    await add(rows);
  }
  frame.src = "about:blank";
}

function LayerSweep({ frame, busy, now, setBusy, done }: { frame: React.RefObject<HTMLIFrameElement | null>; busy: boolean;
                     now: string | null; setBusy: (s: string | null) => void; done: () => void }) {
  const params = useSearchParams();
  const [views, setViews] = useState<string[]>(LAYER_VIEWS.map((v) => v.key));
  const [filter, setFilter] = useState("");
  const [sets, setSets] = useState(true);
  const stop = useRef(false);
  const autorun = useRef(false);
  const n = layerTargets(filter).length;
  const run = useCallback(async () => {
    if (!frame.current) return;
    stop.current = false;
    const d = new Date();
    const p2 = (x: number) => String(x).padStart(2, "0");
    const id = `${d.getFullYear()}${p2(d.getMonth() + 1)}${p2(d.getDate())}-${p2(d.getHours())}${p2(d.getMinutes())}${p2(d.getSeconds())}`;
    const how = `Time map layers (${views.join(", ")}${filter.trim() ? `; "${filter.trim()}"` : ""})`;
    try {
      await timeLayers(frame.current, views, filter, sets, setBusy,
        async (rows) => { if (rows.length) await api.speedSweepAdd(id, rows, how).then(done).catch(() => {}); }, () => stop.current);
    } finally {
      setBusy(null);
      done();
    }
  }, [frame, views, filter, sets, setBusy, done]);
  useEffect(() => { // speed.bat --layers opens /speed?tab=sweeps&run=layers
    if (params.get("run") === "layers" && !autorun.current && frame.current) { autorun.current = true; run(); }
  }, [params, run, frame]);
  return (
    <div className="card">
      <div className="card-head">
        <h2 style={{ margin: 0 }}>Time map layers</h2>
        {busy ? <button onClick={() => { stop.current = true; }}>Stop</button> : <button onClick={run} disabled={!views.length || !n}>Time map layers</button>}
      </div>
      <p className="small ink-2" style={{ marginTop: 4 }}>
        Opens the map in this tab (out of sight), then ticks each layer on, off and on again, one at a time, at each view picked,
        then a few sets of layers together ({LAYER_SETS.map(([k]) => k).join(", ")}). Each row is the time from ticking to the map
        having drawn it, and the data it fetched. &quot;First&quot; is the first time on the page, &quot;again&quot; the second.
        About 10 minutes a view on the full data; keep this window in front, as a hidden window draws slowly. Results are kept
        below with the sweeps, compared with the run before. <code>.\speed.bat --layers</code> opens this page and starts it.
      </p>
      <div className="controls">
        {LAYER_VIEWS.map((v) => (
          <label key={v.key} className="small"><input type="checkbox" checked={views.includes(v.key)} disabled={busy}
            onChange={(e) => setViews((cur) => (e.target.checked ? [...cur, v.key] : cur.filter((x) => x !== v.key)))} /> {v.label}</label>))}
        <label className="small"><input type="checkbox" checked={sets} disabled={busy || !!filter.trim()} onChange={(e) => setSets(e.target.checked)} /> Sets of layers</label>
        <input id="speed-layer-filter" placeholder="Only layers with…" value={filter} disabled={busy} onChange={(e) => setFilter(e.target.value)} />
        <span className="small muted">{n} layers</span>
      </div>
      {now && <p className="small" role="status">{now}</p>}
    </div>
  );
}

function Sweeps({ summary }: { summary: SpeedSummary | null }) {
  const [list, setList] = useState<SpeedSweep[] | null>(null);
  const [st, setSt] = useState<SpeedSweepStatus | null>(null);
  const [browser, setBrowser] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const stop = useRef(false);
  const load = useCallback(() => api.speedSweeps().then((d) => setList(d.sweeps)).catch(() => setList([])), []);
  useEffect(() => { load(); api.speedSweepStatus().then(setSt).catch(() => {}); }, [load]);
  useEffect(() => {
    if (!st?.running) return;
    const t = setInterval(() => api.speedSweepStatus().then((s) => { setSt(s); if (!s.running) load(); }).catch(() => {}), 2000);
    return () => clearInterval(t);
  }, [st?.running, load]);

  const everything = async () => {
    stop.current = false;
    const s = await api.speedSweepStart();
    setSt(s);
    const id = s.id;
    if (!id || !frame.current) return;
    const { pages, layers } = sweepTargets(summary);
    const rows: SpeedSweepRow[] = [];
    const send = () => api.speedSweepAdd(id, rows.splice(0)).catch(() => {});
    for (const [i, p] of pages.entries()) {
      if (stop.current) break;
      setBrowser(`Page ${i + 1} of ${pages.length}: ${p}`);
      rows.push(await timeInFrame(frame.current, p, null, () => stop.current));
      if (rows.length >= 10) await send();
    }
    for (const [i, l] of layers.entries()) {
      if (stop.current) break;
      setBrowser(`Map layer ${i + 1} of ${layers.length}: ${layerName(l.id)}`);
      rows.push(await timeInFrame(frame.current, `/?l=1&p=map.none.........${encodeURIComponent(l.letter)}`, l.id, () => stop.current));
      if (rows.length >= 10) await send();
    }
    await send();
    frame.current.src = "about:blank";
    setBrowser(null);
    load();
  };
  const halt = () => { stop.current = true; api.speedSweepStop().then(setSt).catch(() => {}); };
  const busy = !!browser || !!st?.running;

  return (
    <Grid>
      <LayerSweep frame={frame} busy={busy} now={browser} setBusy={setBrowser} done={load} />
      <div className="card">
        <div className="card-head">
          <h2 style={{ margin: 0 }}>Time everything</h2>
          {busy ? <button onClick={halt}>Stop</button> : <button onClick={everything}>Time everything</button>}
        </div>
        <p className="small ink-2" style={{ marginTop: 4 }}>
          Every API call that needs no inputs (on the server), then every page, every tab you have opened lately and every map layer
          (in this tab, one at a time). Live ships and planes, downloads and streams are left out. Takes 10 to 20 minutes on the full data;
          keep this tab open. <code>.\speed.bat</code> times the API calls without the browser. The app also times every API call once a week
          with the weekly self check.
        </p>
        {st?.running && <p className="small" role="status">API calls: {st.done} of {st.of} {st.now && <span className="muted">({st.now.replace(/^\/api\/v1/, "")})</span>}</p>}
        {browser && <p className="small" role="status">{browser}</p>}
        {st?.error && <p className="error small">{st.error}</p>}
        <iframe ref={frame} title="Sweep" aria-hidden tabIndex={-1}
          style={{ position: "fixed", left: -12000, top: 0, width: 1280, height: 860, border: 0 }} />
      </div>
      {list === null ? <p className="muted">Loading…</p> : list.length === 0 ? <p className="muted">No sweeps yet.</p> : list.map((s) => (
        <div className="card" key={s.id}>
          <div className="card-head">
            <h3 style={{ margin: 0 }}>{new Date(s.at).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })} <span className="muted small">{s.how}</span></h3>
            <button className="small" onClick={() => setOpen(open === s.id ? null : s.id)}>{open === s.id ? "Less" : "Slowest 25"}</button>
          </div>
          <p className="small" style={{ margin: "4px 0" }}>
            {(Object.entries(s.kinds) as [SpeedKind, { count: number; total_s: number; slow: number; failed: number }][]).map(([k, v]) =>
              `${v.count} ${k === "api" ? "API calls" : k === "page" ? "pages" : "map layers"} in ${Math.round(v.total_s)} s (${v.slow} slow${v.failed ? `, ${v.failed} failed` : ""})`).join("; ")}
          </p>
          {s.slower.length > 0 && (
            <p className="small"><b className="error">{s.slower.length} got over 50% slower</b> since the sweep before: {s.slower.slice(0, 5).map((x) =>
              `${shown(x.kind, x.name)} ${secs(x.before_ms)} → ${secs(x.ms)}`).join("; ")}{s.slower.length > 5 ? " …" : ""}</p>
          )}
          {open === s.id && (
            <div className="table-scroll"><table className="summary-table" style={{ width: "100%" }}>
              <thead><tr><th>What</th><th className="num">Time</th><th className="num">Queries</th><th className="num">Same one</th><th>Note</th></tr></thead>
              <tbody>{s.slowest.map((r, i) => (
                <tr key={i}><td className="small">{KIND_NAME[r.kind]}: {shown(r.kind, r.name)}</td><td className="num nowrap">{secs(r.ms)}</td>
                  <td className="num">{r.queries ?? ""}</td><td className="num">{r.repeat && r.repeat > 1 ? r.repeat : ""}</td>
                  <td className="small">{r.error ?? (r.status && r.status >= 500 ? `HTTP ${r.status}` : "")}</td></tr>))}</tbody>
            </table></div>
          )}
        </div>
      ))}
    </Grid>
  );
}

/** The process that answered most of a call's visits: Look inside runs there, where its kept answers are. */
const mostly = (d: SpeedSummary | null, path: string) =>
  Object.entries(d?.kinds.api.find((r) => r.name === path)?.by ?? {}).sort((a, b) => b[1] - a[1])[0]?.[0];

const span = (s: number) => (s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const mb = (b: number | null | undefined) => (b == null ? "–" : b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`);

function Processes() {
  const [d, setD] = useState<ApiProcesses | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    const ask = () => api.speedProcesses().then((x) => { if (on) { setD(x); setErr(null); } }).catch((e) => { if (on) setErr(String((e as Error).message ?? e)); });
    ask();
    const t = setInterval(ask, 5000);
    return () => { on = false; clearInterval(t); };
  }, []);
  if (!d) return err ? <p className="error">{err}</p> : <p className="muted">Loading…</p>;
  const memory = [...d.processes.map((p) => p.memory), d.door?.memory].reduce<number>((a, b) => a + (b ?? 0), 0);
  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>The app&apos;s processes</h2>
      {err && <p className="error">{err}</p>}
      <p className="small ink-2">
        {d.readers
          ? <>The keeper does everything that changes something, the live collectors and the background work. The readers only answer calls that read.
            {d.same_page ? " A page keeps to one reader unless that one is clearly busier." : " Each call goes to the least busy reader."}</>
          : <>The app runs as one process: extra processes for reading are off.</>}{" "}
        Change it in <Link href="/settings#web-app">Settings &gt; How the web app runs</Link>.
      </p>
      <div className="table-scroll"><table className="summary-table" style={{ width: "100%" }}>
        <thead><tr><th>Process</th><th>State</th><th colSpan={2}>Processor use, last minute</th><th className="num">Calls, last minute</th><th className="num">Calls</th>
          <th className="num">Working on now</th><th className="num">Memory</th></tr></thead>
        <tbody>{d.processes.map((p) => (
          <tr key={p.process}>
            <td>{p.process}</td>
            <td className="small">{p.up ? `running for ${span(p.up_s)}` : <span className="error">stopped, being started again{p.process === "keeper" ? "" : "; the keeper answers for it"}</span>}
              {p.restarts > 0 && <span className="muted"> (started again {p.restarts === 1 ? "once" : `${p.restarts} times`})</span>}</td>
            <td style={{ width: 120 }}>{p.busy != null && <Bar ms={p.busy * 100} cap={100} slow={80} />}</td>
            <td className="num nowrap">{p.busy == null ? "–" : `${Math.round(p.busy * 100)}%`}</td>
            <td className="num">{p.calls_minute?.toLocaleString() ?? "–"}</td><td className="num">{p.calls.toLocaleString()}</td>
            <td className="num">{p.now}</td><td className="num nowrap">{mb(p.memory)}</td>
          </tr>))}</tbody>
      </table></div>
      <p className="small muted">100% is one processor core kept busy all minute. Looked at every 5 seconds. Memory in all: {mb(memory)}.</p>
    </div>
  );
}

function SpeedPageInner() {
  const params = useSearchParams();
  const router = useRouter();
  const tab = (TABS.find(([k]) => k === params.get("tab"))?.[0] ?? "slowest") as Tab;
  const [days, setDays] = useState(7);
  const [d, setD] = useState<SpeedSummary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [look, setLook] = useState<string | null>(null);
  useEffect(() => { api.speed(days).then(setD).catch((e) => setErr(String((e as Error).message ?? e))); }, [days]);
  const slowMs = (k: SpeedKind) => (d?.slow_s[k] ?? 5) * 1000;
  const top = (k: SpeedKind) => d?.kinds[k]?.[0];

  return (
    <Grid>
      <div>
        <h1 style={{ marginBottom: 4 }}>Speed</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          How long API calls, pages and map layers take on this PC, timed as you use the app, slowest first, each with a best guess at
          why. Look inside runs one call again and shows where its time went. Settings: <Link href="/settings#speed">How the web app runs &gt; Speed</Link>.
          See also <Link href="/selfcheck">Self check</Link>.
        </p>
        <div className="controls">
          <div className="seg">{TABS.map(([k, label]) => (
            <button key={k} className={tab === k ? "on" : ""} aria-pressed={tab === k} onClick={() => router.replace(k === "slowest" ? "/speed" : `/speed?tab=${k}`)}>{label}</button>))}
          </div>
          {tab !== "sweeps" && tab !== "processes" && (
            <label className="small">Last <select id="speed-days" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[1, 7, 14, 30].map((n) => <option key={n} value={n}>{n === 1 ? "day" : `${n} days`}</option>)}</select></label>
          )}
        </div>
      </div>
      {err && <p className="error">{err}</p>}
      {d && !d.recording && <p className="ink-2">Timing is switched off (Settings &gt; How the web app runs &gt; Speed): only sweeps are kept.</p>}
      {look && <Inside path={look} process={mostly(d, look)} close={() => setLook(null)} />}
      {tab === "slowest" && d && (
        <>
          <div className="tiles" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10 }}>
            {(["page", "api", "layer"] as SpeedKind[]).map((k) => {
              const r = top(k);
              return (
                <div className="card" key={k}>
                  <div className="small muted">Slowest {k === "api" ? "API call" : KIND_NAME[k].toLowerCase()} (median)</div>
                  <div style={{ fontSize: 28, fontWeight: 700 }} className={r && r.median_ms > slowMs(k) ? "error" : ""}>{r ? secs(r.median_ms) : "–"}</div>
                  <div className="small">{r ? shown(k, r.name) : "nothing timed yet"}</div>
                </div>);
            })}
            <div className="card">
              <div className="small muted">Got slower than the {days} days before</div>
              <div style={{ fontSize: 28, fontWeight: 700 }}>{d.slower}</div>
              <div className="small">of {(d.kinds.api.length + d.kinds.page.length + d.kinds.layer.length).toLocaleString()} timed; {(d.timed.api ?? 0).toLocaleString()} calls</div>
            </div>
          </div>
          <div className="card">
            <h2 style={{ marginTop: 0 }}>Slowest API calls</h2>
            <Table kind="api" rows={d.kinds.api} slowMs={slowMs("api")} look={setLook} limit={10} />
            <p className="small"><Link href="/speed?tab=api">Every API call</Link></p>
          </div>
          <div className="card">
            <h2 style={{ marginTop: 0 }}>Slowest pages</h2>
            <p className="small muted" style={{ marginTop: 0 }}>From opening to the last of its data arriving</p>
            <Table kind="page" rows={d.kinds.page} slowMs={slowMs("page")} look={setLook} limit={8} />
          </div>
          <div className="card">
            <h2 style={{ marginTop: 0 }}>Slowest map layers</h2>
            <p className="small muted" style={{ marginTop: 0 }}>From ticking a layer to the map having drawn it</p>
            <Table kind="layer" rows={d.kinds.layer} slowMs={slowMs("layer")} look={setLook} limit={8} />
          </div>
        </>
      )}
      {(tab === "api" || tab === "page" || tab === "layer") && d && (
        <div className="card"><Table kind={tab} rows={d.kinds[tab]} slowMs={slowMs(tab)} look={setLook} /></div>
      )}
      {tab === "sweeps" && <Sweeps summary={d} />}
      {tab === "processes" && <Processes />}
      {!d && !err && <p className="muted">Loading…</p>}
    </Grid>
  );
}

export default function SpeedPage() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <SpeedPageInner />
    </Suspense>
  );
}
