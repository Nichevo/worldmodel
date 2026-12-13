"use client";

import { news, type MorningExtras } from "@/lib/whatsnew";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ProblemReportButton } from "@/components/ProblemReport";
import { api, type LastNight } from "@/lib/api";
import { useSettings } from "@/lib/settings";

// The Briefing's note on the last scheduled refresh (Settings: refresh_note): what came in, what
// failed, and when the new build went live. Shown until closed; closing is kept in this browser.
const CLOSED = "worldmodel-last-night-closed";

const clock = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "";

export function LastNightNote() {
  const s = useSettings();
  const [run, setRun] = useState<LastNight | null>(null);
  const [closed, setClosed] = useState<string | null>(null);
  const [extra, setExtra] = useState<MorningExtras | null>(null);
  useEffect(() => {
    try { setClosed(localStorage.getItem(CLOSED)); } catch { /* private window */ }
    if (s.refresh_note === false) return;
    api.lastNight().then((d) => setRun(d.run)).catch(() => setRun(null));
    news.morning().then(setExtra).catch(() => setExtra(null));
  }, [s.refresh_note]);
  if (!run || s.refresh_note === false || closed === run.id) return null;
  const close = () => {
    try { localStorage.setItem(CLOSED, run.id); } catch { /* shows again next time */ }
    setClosed(run.id);
  };
  const bad = run.failed.length > 0 || run.status === "failed";
  const names = run.failed.slice(0, 4).map((f) => f.name);
  const more = run.failed.length - names.length;
  return (
    <div className={`last-night ${bad ? "warn" : ""}`} role="status">
      <b>Last night&apos;s refresh</b> ran from {clock(run.started_at)}{run.finished_at ? ` to ${clock(run.finished_at)}` : ""}.{" "}
      {run.new} source{run.new === 1 ? "" : "s"} brought something new, {run.unchanged} {run.unchanged === 1 ? "was" : "were"} unchanged
      {run.failed.length ? <> and {run.failed.length} failed: <b>{names.join(", ")}</b>{more > 0 ? ` and ${more} more` : ""}</> : null}.{" "}
      {run.status === "failed" ? <>The new build did not pass its checks, so the app kept the last good one{run.error ? ` (${run.error})` : ""}.</>
        : run.build_skipped ? "Nothing new to build, so the app kept the same build."
        : run.build_id ? <>The new build went live{run.finished_at ? ` at ${clock(run.finished_at)}` : ""}.</> : null}
      {extra && extra.slower.length > 0 && <div className="small" style={{ marginTop: 4 }}>
        Slower pages this week: {extra.slower.slice(0, 3).map((x) => `${x.name} ${(x.before_ms / 1000).toFixed(1)} s → ${(x.now_ms / 1000).toFixed(1)} s`).join("; ")}.{" "}
        <Link href="/speed">Speed</Link></div>}
      {extra?.github && extra.github.failed.length > 0 && <div className="small" style={{ marginTop: 4 }}>
        The app&apos;s own checks on GitHub failed for the latest code: {extra.github.failed.map((f, k) => <span key={f.name}>{k ? ", " : ""}{f.url ? <a href={f.url} target="_blank" rel="noreferrer">{f.name}</a> : f.name}</span>)}.
        {" "}Wait for a fix before running update.bat.</div>}
      <div className="small" style={{ marginTop: 6 }}>
        <Link href="/data#sources-health">See every source</Link>
        {bad && <> · <ProblemReportButton what={`Last night's refresh: ${run.failed.map((f) => `${f.source_id}: ${f.error}`).join("; ")}`} /></>}
        {" "}· <button className="link small" onClick={close}>Close</button>
      </div>
    </div>
  );
}
