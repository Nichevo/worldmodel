"use client";

import Fold from "@/components/Fold";
import { ProblemReportButton } from "@/components/ProblemReport";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api, type Problem } from "@/lib/api";
import { useDensity } from "@/lib/density";
import { dayText, timeText } from "@/lib/format";
import { useSettings } from "@/lib/settings";

// Refresh problems in plain words: each failed check, failed download or stopped build
// from the refresh log, how often it has happened and whether a later run fixed it.
const KIND = { fetch: "Download", check: "Check", warning: "Warning", build: "Build" } as Record<string, string>;

function repeats(p: Problem): string {
  if (p.times === 1) return `Happened once, ${timeText(p.last_seen)}.`;
  const row = p.in_a_row > 1 ? ` The last ${p.in_a_row} runs in a row.` : "";
  return `Happened ${p.times} times since ${dayText(p.first_seen)}, most recently ${timeText(p.last_seen)}.${row}`;
}

// A ready-to-paste summary for the project thread.
function details(p: Problem): string {
  return [
    `${p.title} (${p.kind === "fetch" ? "download" : p.kind === "check" ? "validation check" : p.kind === "warning" ? "warning, nothing stopped" : "build"})`,
    p.source_id ? `Source: ${p.source_name && p.source_name !== p.source_id ? `${p.source_name} (${p.source_id})` : p.source_id}` : "",
    p.check_id ? `Check: ${p.check_id}` : "",
    `Detail: ${p.summary}`,
    ...p.examples.map((e) => `  ${e}`),
    repeats(p),
    p.build_id ? `Build report: var\\warehouse\\reports\\${p.build_id}.md` : "",
  ].filter(Boolean).join("\n");
}

function ProblemItem({ p, start }: { p: Problem; start?: boolean }) {
  const [copied, setCopied] = useState(false);
  const copy = () => navigator.clipboard?.writeText(details(p)).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); });
  return (
    <Fold start={start} head={<>
      <span className={`status ${p.open ? (p.kind === "warning" ? "warn" : "critical") : "off"}`}>{KIND[p.kind] ?? "Build"}</span>
      <span className="grow"><b>{p.title.replace(/^Download failed: /, "")}</b></span>
      <span className="small muted nowrap">{p.in_a_row > 1 ? `${p.in_a_row} in a row, ` : p.times > 1 ? `${p.times} times, ` : ""}{dayText(p.last_seen, { year: "auto" })}</span>
    </>}>
      <p className="small">{p.explain} {p.open && p.todo}</p>
      {p.summary && p.summary !== p.explain && <p className="small"><code style={{ wordBreak: "break-word" }}>{p.summary}</code></p>}
      {p.examples.length > 0 && (
        <details className="small">
          <summary>What failed ({p.examples.length}{p.examples.length >= 12 ? "+" : ""} lines)</summary>
          <ul className="problem-rows">{p.examples.map((e, i) => <li key={i}><code>{e}</code></li>)}</ul>
        </details>
      )}
      <p className="small ink-2">{repeats(p)}{!p.open && p.fixed_at ? ` Fixed by the run of ${timeText(p.fixed_at)}.` : ""}</p>
      <p className="small">
        <button className="small" onClick={copy}>{copied ? "Copied" : "Copy details"}</button>
        {p.build_id && <span className="muted"> Report: <code>var\warehouse\reports\{p.build_id}.md</code></span>}
      </p>
    </Fold>
  );
}

export default function ProblemsCard() {
  const [list, setList] = useState<Problem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.problems().then(setList).catch((e) => setError(String(e.message || e))); }, []);
  const open = (list ?? []).filter((p) => p.open);
  const fixed = (list ?? []).filter((p) => !p.open);
  return (
    <div className="card" id="problems">
      <div className="card-head">
        <h3 style={{ margin: 0 }}>Problems{open.length ? ` (${open.length} open)` : ""}</h3>
        {open.length > 0 && <ProblemReportButton what={open.slice(0, 8).map((p) => `${p.kind}: ${p.summary ?? p.key}`).join("\n")} />}
      </div>
      {error && <p className="error">{error}</p>}
      {!list && !error && <p className="muted">Loading…</p>}
      {list && <p className="ink-2 small" style={{ marginTop: 0 }}>
        {open.length === 0 ? `No open problems: the latest refresh passed${fixed.length ? " and fixed everything listed below" : ""}.`
          : "From the refresh log, latest first. One stays open until a later refresh passes (or, for a download, fetches that source). The app keeps the last good data meanwhile."}
      </p>}
      {open.map((p) => <ProblemItem key={p.key} p={p} start={open.length === 1} />)}
      {fixed.length > 0 && <Fold head={<span className="grow ink-2">Fixed <span className="small muted">{fixed.length}</span></span>}>{fixed.map((p) => <ProblemItem key={p.key} p={p} />)}</Fold>}
    </div>
  );
}

// Problems already shown in the banner (by key), kept in this browser. A problem goes in once
// it has been hidden with the cross or seen on Data status, so the banner names each failure
// once and then leaves it to the Problems list. A key is dropped when its problem is fixed,
// so the same failure coming back later shows again.
const SEEN = "worldmodel-problems-seen";
function readSeen(): string[] {
  try { return JSON.parse(localStorage.getItem(SEEN) || "[]"); } catch { return []; }
}
function writeSeen(keys: string[]) {
  try { localStorage.setItem(SEEN, JSON.stringify(keys)); } catch { /* private window: shows again next time */ }
}

// Open problems not yet hidden or seen on Data status (the top menu's dot on the compact map page).
export async function freshProblems(): Promise<Problem[]> {
  const seen = readSeen();
  return (await api.problems()).filter((p) => p.open && p.kind !== "warning" && !seen.includes(p.key));
}

// The compact map page shows each new problem's notice once, then leaves a dot on the Data menu.
const MAP_SHOWN = "worldmodel-problems-shown-on-map";
function readMapShown(): string[] {
  try { return JSON.parse(localStorage.getItem(MAP_SHOWN) || "[]"); } catch { return []; }
}

// One line at the top of every page while a new problem is open (switchable in Settings).
export function ProblemBanner() {
  const s = useSettings();
  const path = usePathname();
  const density = useDensity();
  const folded = path === "/" && density === "compact";
  const [open, setOpen] = useState<Problem[]>([]);
  const [seen, setSeen] = useState<string[]>([]);
  const [shownOnMap, setShownOnMap] = useState<string[]>([]);
  useEffect(() => {
    if (!s.problem_banner) return;
    api.problems().then((l) => {
      const now = l.filter((p) => p.open && p.kind !== "warning");  // warnings stop nothing: Data status lists them
      const keys = new Set(now.map((p) => p.key));
      // Data status lists them all, so being there counts as having seen them.
      const kept = path === "/data" ? [...keys] : readSeen().filter((k) => keys.has(k));
      writeSeen(kept);
      setSeen(kept);
      setOpen(now);
      // Read before this visit's notice adds to it, so the notice stays up while the page is open.
      const shown = readMapShown().filter((k) => keys.has(k));
      setShownOnMap(shown);
      if (path === "/") {
        try { localStorage.setItem(MAP_SHOWN, JSON.stringify([...new Set([...shown, ...now.map((p) => p.key)])])); } catch { /* shows again next time */ }
      }
    }).catch(() => setOpen([]));
  }, [path, s.problem_banner]);
  const fresh = open.filter((p) => !seen.includes(p.key));
  if (!s.problem_banner || fresh.length === 0 || path === "/data") return null;
  if (folded && fresh.every((p) => shownOnMap.includes(p.key))) return null;
  const p = fresh[0];
  const hide = () => { const all = [...new Set([...seen, ...fresh.map((x) => x.key)])]; writeSeen(all); setSeen(all); };
  return (
    <div className="banner critical" role="status">
      New refresh problem: <b>{p.title}</b>{p.times > 1 ? ` (${p.times} times, ${p.in_a_row} in a row)` : ""}
      {fresh.length > 1 ? ` and ${fresh.length - 1} more` : ""}. The app keeps the last good data.{" "}
      See <Link href="/data#problems">Data status</Link>.{" "}
      <button className="link" onClick={hide} title="Hide until a new problem comes up; they stay listed on Data status">Hide</button>
    </div>
  );
}
