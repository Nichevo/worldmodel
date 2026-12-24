"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import EChart from "@/components/EChart";
import { BuildTimesChart } from "@/components/Builds";
import Fold from "@/components/Fold";
import Grid from "@/components/Grid";
import { api, type RefreshRun, type RefreshSource, type Storage } from "@/lib/api";
import { changesOption, healthOption, spaceOption } from "@/lib/charts";
import { clock, compact, countText, dayText, SOURCE_SHORT, timeText } from "@/lib/format";
import { useRows } from "@/lib/rows";

// Data status: how much room the data folder takes against the limits in
// Settings, a button to free space, and charts of every refresh from the
// pipeline's refresh log (space over time, rows changed, health).
const gb = (b: number) => `${(b / 1024 ** 3).toFixed(b < 10 * 1024 ** 3 ? 2 : 1)} GB`;
const pc = (x: number) => `${Math.round(x * 100)}%`;
const mb = (b: number) => (b >= 1024 ** 3 ? gb(b) : `${(b / 1024 ** 2).toFixed(1)} MB`);
const level = (st: Storage, l: Storage["limits"][number]): { label: string; tone: string } => {
  if (l.key === "drive") return l.level === "ok" ? { label: "OK", tone: "ok" } : { label: "Low on space", tone: "warn" };
  return {
    ok: { label: "OK", tone: "ok" }, warn: { label: `Over ${Math.round(st.warn_at * 100)}%`, tone: "warn" },
    critical: { label: `Over ${Math.round(st.critical_at * 100)}%`, tone: "warn" }, full: { label: "Limit reached", tone: "warn" },
  }[l.level];
};

export function StorageCard() {
  const [st, setSt] = useState<Storage | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.storage().then(setSt).catch((e) => setMsg(String(e.message || e)));
  useEffect(() => { load(); }, []);
  const free = async () => {
    if (!st || !window.confirm(`Delete old raw downloads (${mb(st.freeable)})? The newest two downloads of each source are kept, and nothing the app shows is affected.`)) return;
    setBusy(true);
    try {
      const r = await api.freeUp();
      setMsg(`Freed ${mb(r.freed_bytes)} (${r.removed.length} old downloads).`);
      load();
    } catch (e) {
      setMsg(String((e as Error).message || e));
    } finally {
      setBusy(false);
    }
  };
  if (!st) return <div className="card" id="storage"><p className="muted">{msg ?? "Loading…"}</p></div>;
  const shown = st.categories.filter((c) => c.bytes > 0);
  return (
    <div className="card" id="storage">
      <p className="ink-2" style={{ marginTop: 0 }}>
        The data folder <code>{st.home}</code> holds {gb(st.total)}. Limits are set in <Link href="/settings">Settings</Link>;
        warnings show at {Math.round(st.warn_at * 100)}% and {Math.round(st.critical_at * 100)}%. Nothing is deleted on its own.
        Saved planes, ships, news and History are kept for the time set in <Link href="/settings#expiry">Settings</Link>, with a warning before they start to go.
      </p>
      {st.limits.map((l) => {
        const share = l.limit ? l.used / l.limit : 0;
        return (
          <div className="limit" key={l.key}>
            <div className="limit-head">
              <b>{l.label}</b> <span className="muted">{gb(l.used)} of {gb(l.limit)} ({(share * 100).toFixed(share < 0.1 ? 1 : 0)}%)
                {l.key === "drive" && l.free != null ? `, ${gb(l.free)} free` : ""}</span>
              <span className={`status ${level(st, l).tone}`}>{level(st, l).label}</span>
            </div>
            <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share * 100)} aria-label={l.label}>
              <div className={`fill ${l.level}`} style={{ width: `${Math.min(100, share * 100)}%` }} />
              {l.key !== "drive" && <><i style={{ left: pc(st.warn_at) }} title={pc(st.warn_at)} /><i style={{ left: pc(st.critical_at) }} title={pc(st.critical_at)} /></>}
            </div>
          </div>
        );
      })}
      <table className="small" style={{ marginTop: 8 }}>
        <thead><tr><th>What</th><th className="num">Size</th></tr></thead>
        <tbody>
          {(shown.length ? shown : st.categories).map((c) => (
            <tr key={c.key}><td>{c.label}</td><td className="num">{mb(c.bytes)}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="small">
        <button onClick={free} disabled={busy || st.freeable === 0}>Free up space</button>{" "}
        <span className="muted">
          {st.freeable > 0 ? `${mb(st.freeable)} of old raw downloads can go (the newest two per source are kept).` : "No old downloads to remove."}
        </span>
        {msg && <span> {msg}</span>}
      </p>
    </div>
  );
}

const CATS = [
  { key: "raw", label: "Raw downloads" }, { key: "vintages", label: "Vintages" }, { key: "builds", label: "Builds" },
  { key: "reports", label: "Reports" }, { key: "pictures", label: "Pictures" }, { key: "user", label: "Your files" }, { key: "other", label: "Other" },
];

// A source worth a line in a run: it brought something, failed or waits. The others were not due or came back the same.
const did = (s: RefreshSource) => s.status === "new" || s.status === "error" || s.status === "waiting" || (s.added ?? 0) + (s.changed ?? 0) + (s.removed ?? 0) > 0;
const quiet = (r: RefreshRun) => r.status === "ok" && r.kind !== "build" && !r.sources.some(did);
const sum = (r: RefreshRun, k: "added" | "changed" | "removed") => r.sources.reduce((t, s) => t + (s[k] ?? 0), 0);
const took = (r: RefreshRun) => (r.finished_at ? (new Date(r.finished_at).getTime() - new Date(r.started_at).getTime()) / 60000 : null);
const minutes = (m: number | null) => (m === null ? "–" : m < 1.5 ? `${Math.round(m * 60)} s` : m < 90 ? `${Math.round(m)} min` : `${(m / 60).toFixed(1)} hours`);
const RANGES = [["7", "7 days"], ["30", "30 days"], ["", "All"]] as const;

export function RefreshHistoryCard() {
  const [all, setAll] = useState<RefreshRun[] | null>(null);
  const [limit, setLimit] = useState(100 * 1024 ** 3);
  const [error, setError] = useState<string | null>(null);
  const [days, setDays] = useState<string>("30");
  const [withQuiet, setWithQuiet] = useState(false);
  useEffect(() => {
    api.refreshLog().then(setAll).catch((e) => setError(String(e.message || e)));
    api.storage().then((s) => setLimit(s.limits[0].limit)).catch(() => {});
  }, []);
  const inRange = useMemo(() => {
    const from = days ? Date.now() - Number(days) * 86_400_000 : 0;
    return (all ?? []).filter((r) => new Date(r.started_at).getTime() >= from);
  }, [all, days]);
  const nQuiet = useMemo(() => inRange.filter(quiet).length, [inRange]);
  const runs = useMemo(() => (withQuiet ? inRange : inRange.filter((r) => !quiet(r))), [inRange, withQuiet]);

  // Runs are labelled by day, with the time too when a day has more than one.
  const pts = useMemo(() => {
    const day = runs.map((r) => dayText(r.started_at, { year: false }));
    return runs.map((r, i) => ({ label: day.filter((x) => x === day[i]).length > 1 ? `${day[i]} ${clock(r.started_at)}` : day[i], when: timeText(r.started_at) }));
  }, [runs]);
  const withDisk = useMemo(() => runs.map((r, i) => ({ r, p: pts[i] })).filter((x) => x.r.disk), [runs, pts]);
  const usedCats = CATS.filter((c) => withDisk.some((x) => (x.r.disk?.[c.key] ?? 0) > 0));
  const space = useCallback(() => spaceOption(withDisk.map((x) => x.p), usedCats, withDisk.map((x) => x.r.disk!), limit), [withDisk, limit]); // eslint-disable-line react-hooks/exhaustive-deps
  const changes = useCallback(() => changesOption(pts, runs.map((r) => sum(r, "added")), runs.map((r) => sum(r, "changed")), runs.map((r) => sum(r, "removed"))), [runs, pts]);
  const health = useCallback(() => healthOption(runs.map((r, i) => ({
    ...pts[i], ok: r.status === "ok", minutes: took(r),
    note: r.error ?? (r.checks ? `${r.checks.pass} checks passed, ${r.checks.warn} warnings, ${r.checks.fail} failed` : "")
      + (r.sources.some((s) => s.status === "error") ? `; fetch failed: ${r.sources.filter((s) => s.status === "error").map((s) => s.source_id).join(", ")}` : ""),
  }))), [runs, pts]);
  const newest = useMemo(() => [...runs].reverse(), [runs]);
  const { rows, more } = useRows(newest, { step: 30, what: "runs", again: `${days}|${withQuiet}` });

  if (error) return <div className="card"><p className="error">{error}</p></div>;
  if (!all) return <div className="card"><p className="muted">Loading…</p></div>;
  if (!all.length) return <div className="card"><p className="muted">No refreshes logged yet. Run <code>.\refresh.bat</code> to fetch the latest data.</p></div>;
  return (
    <>
      <div className="chips-row small">
        <span className="seg" role="group" aria-label="How far back">
          {RANGES.map(([k, l]) => <button key={k} className={days === k ? "on" : ""} aria-pressed={days === k} onClick={() => setDays(k)}>{l}</button>)}</span>
        {(nQuiet > 0 || withQuiet) && <label title="The timetables look every hour; most looks find nothing new"><input type="checkbox" checked={withQuiet} onChange={(e) => setWithQuiet(e.target.checked)} /> With the {nQuiet} that found nothing new</label>}
      </div>
      {runs.length === 0 ? <div className="card"><p className="muted">Nothing new came in over this time.</p></div> : <>
        <div className="card">
          <Grid className="two">
            <div>
              <h3>Rows changed by each run</h3>
              <EChart option={changes} height={200} label="Rows added, changed and removed by each refresh" />
            </div>
            <div>
              <h3>Minutes each run took, failed ones in red</h3>
              <EChart option={health} height={200} label="How long each refresh took; failed runs in red" />
            </div>
            <div>
              <h3>Space used after each run, GB</h3>
              {withDisk.length ? <EChart option={space} height={200} label="Disk space used after each refresh, by category" />
                : <p className="small muted">No sizes yet; the next refresh records them.</p>}
            </div>
            <BuildTimesChart />
          </Grid>
        </div>
        <div className="card">
          <h3>Each run, newest first</h3>
          {rows.map((r) => <Run key={r.started_at + r.kind} r={r} />)}
          {more}
        </div>
      </>}
    </>
  );
}

const KIND: Record<string, string> = { refresh: "Refresh", build: "Build only", load: "Your files" };

// One run: what came of it in a line; press it for the sources that brought something or failed.
function Run({ r }: { r: RefreshRun }) {
  const [rest, setRest] = useState(false);
  const worth = r.sources.filter(did);
  const n = (k: RefreshSource["status"]) => r.sources.filter((s) => s.status === k).length;
  const moved = sum(r, "added") + sum(r, "changed") + sum(r, "removed");
  const said = [n("new") && `${n("new")} new`, n("error") && `${n("error")} failed`, n("waiting") && `${n("waiting")} waiting`].filter(Boolean).join(", ");
  const shown = rest ? r.sources : worth;
  return (
    <Fold head={<>
      <span className="nowrap run-when">{timeText(r.started_at, { year: "auto" })}</span>
      <span className={`status ${r.status === "ok" ? "ok" : "critical"}`}>{r.status === "ok" ? "Passed" : "Failed"}</span>
      <span className="grow small">{KIND[r.kind] ?? r.kind}{said ? `: ${said}` : r.sources.length ? ": nothing new" : ""}{moved ? <span className="ink-2"> · {compact(moved)} rows changed</span> : null}</span>
      <span className="small muted nowrap">{minutes(took(r))}</span>
    </>}>
      {r.error && <p className="small error">{r.error}</p>}
      {r.checks && <p className="small ink-2">{r.checks.pass} checks passed, {r.checks.warn} {r.checks.warn === 1 ? "warning" : "warnings"}, {r.checks.fail} failed.{r.backfilled ? " Read back from its build report, so it has no sizes or times." : ""}</p>}
      {shown.length > 0 && (
        <div className="table-scroll"><table className="small">
          <thead><tr><th>Source</th><th>What happened</th><th className="num">Download</th><th className="num">Time</th><th className="num">Added</th><th className="num">Changed</th><th className="num">Removed</th></tr></thead>
          <tbody>{shown.map((s) => (
            <tr key={s.source_id}>
              <td>{SOURCE_SHORT[s.source_id] ?? s.source_id}</td>
              <td>{s.status === "error" ? <span className="error">Failed: {s.error}</span> : s.status ? <>{SAID[s.status] ?? s.status}{s.note ? <span className="muted"> ({s.note})</span> : null}</> : <span className="muted">Not asked</span>}</td>
              <td className="num">{s.download_bytes ? mb(s.download_bytes) : "–"}</td>
              <td className="num">{s.seconds !== undefined ? minutes(s.seconds / 60) : "–"}</td>
              <td className="num">{countText(s.added)}</td><td className="num">{countText(s.changed)}</td><td className="num">{countText(s.removed)}</td>
            </tr>))}</tbody>
        </table></div>)}
      {r.sources.length > worth.length && (
        <button className="link small" onClick={() => setRest(!rest)}>{rest ? "Only the ones that brought something or failed" : `Show the ${r.sources.length - worth.length} that were not due or came back the same`}</button>)}
    </Fold>
  );
}
const SAID: Record<string, string> = { new: "Something new", unchanged: "Unchanged", skipped: "Not due", waiting: "Waiting: the site was busy" };
