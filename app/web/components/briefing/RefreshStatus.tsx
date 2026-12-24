"use client";

// The last refresh in one line on the Briefing, with a dot: orange when a source failed or the build did not pass its
// checks. Pressed, it opens the whole account. Settings > Data (refresh_note) switches it off.
import Link from "next/link";
import { useEffect, useState } from "react";
import { ProblemReportButton } from "@/components/ProblemReport";
import { api, type LastNight } from "@/lib/api";
import { clock, dayText, localDay } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { news, type Broke, type MorningExtras } from "@/lib/whatsnew";

export function useRefreshStatus() {
  const s = useSettings();
  const [run, setRun] = useState<LastNight | null>(null);
  const [extra, setExtra] = useState<MorningExtras | null>(null);
  useEffect(() => {
    if (s.refresh_note === false) return;
    api.lastNight().then((d) => setRun(d.run)).catch(() => setRun(null));
    news.morning().then(setExtra).catch(() => setExtra(null));
  }, [s.refresh_note]);
  return s.refresh_note === false ? { run: null, extra: null } : { run, extra };
}
type Status = ReturnType<typeof useRefreshStatus>;

export function RefreshLine({ run, extra, open, onPress }: Status & { open: boolean; onPress: () => void }) {
  if (!run) return null;
  const bad = run.failed.length > 0 || run.status === "failed" || !!extra?.github?.failed.length;
  const at = run.finished_at ?? run.started_at, when = localDay(new Date(at)) === localDay() ? clock(at) : `${dayText(at, { year: "auto" })}, ${clock(at)}`;
  return (
    <button className="link brief-status" aria-expanded={open} onClick={onPress}>
      <i className={bad ? "bad" : ""} aria-hidden />Refreshed {when}: {run.new} source{run.new === 1 ? "" : "s"} new{run.failed.length ? `, ${run.failed.length} failed` : ""}{run.status === "failed" ? ", build not used" : ""}
    </button>
  );
}

export function RefreshDetail({ run, extra, broke }: Status & { broke: Broke[] }) {
  if (!run) return null;
  const fails = run.failed.length ? run.failed : broke;
  return (
    <div className={`brief-panel${run.failed.length || run.status === "failed" ? " warn" : ""}`}>
      <p><b>The last refresh</b> ran {dayText(run.started_at, { year: "auto" })} from {clock(run.started_at)}{run.finished_at ? ` to ${clock(run.finished_at)}` : ""}. {run.new} source{run.new === 1 ? "" : "s"} brought
        something new, {run.unchanged} {run.unchanged === 1 ? "was" : "were"} unchanged and {run.failed.length || "none"} failed.{run.failed.length ? " The app keeps their last good data." : ""}
        {run.status === "failed" ? ` The new build did not pass its checks, so the app kept the last good one${run.error ? ` (${run.error})` : ""}.` : run.build_skipped ? " There was nothing new to build." : ""}</p>
      {fails.length > 0 && <ul>{fails.map((f) => <li key={f.source_id}><b>{f.name}</b>: <span className="ink-2">{f.error}</span></li>)}</ul>}
      {!!extra?.slower.length && <p className="ink-2">Slower pages this week: {extra.slower.slice(0, 3).map((x) => `${x.name}, ${(x.before_ms / 1000).toFixed(1)} s before and ${(x.now_ms / 1000).toFixed(1)} s now`).join("; ")}.</p>}
      {!!extra?.github?.failed.length && <p>The app&apos;s own checks on GitHub failed for the latest code: {extra.github.failed.map((f, k) => <span key={f.name}>{k ? ", " : ""}{f.url ? <a href={f.url} target="_blank" rel="noreferrer">{f.name}</a> : f.name}</span>)}.
        {" "}Wait for a fix before running update.bat.</p>}
      <div className="chips-row small"><Link href="/data#sources-health">Every source</Link>
        {fails.length > 0 && <ProblemReportButton what={`Last refresh: ${fails.map((f) => `${f.source_id}: ${f.error}`).join("; ")}`} />}
        <Link href="/speed">Speed of every page</Link></div>
    </div>
  );
}
