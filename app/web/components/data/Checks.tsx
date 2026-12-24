"use client";

import { useEffect, useState } from "react";
import Fold from "@/components/Fold";
import { api } from "@/lib/api";

// Data status > Builds and checks: what every build is tested for before it goes live, the warnings first.
type Check = Awaited<ReturnType<typeof api.checks>>[number];
const TONE: Record<string, string> = { warn: "warn", fail: "critical", pass: "ok" };
const WORD: Record<string, string> = { warn: "Warning", fail: "Failed", pass: "Passed", skip: "Skipped", info: "Note" };
const ORDER = ["fail", "warn", "skip", "info"];

export default function ChecksCard() {
  const [checks, setChecks] = useState<Check[] | null>(null);
  useEffect(() => { api.checks().then(setChecks).catch(() => setChecks([])); }, []);
  if (!checks?.length) return null;
  const n = (s: string) => checks.filter((c) => c.status === s).length;
  const byEye = checks.find((c) => c.kind === "manual");
  const worth = checks.filter((c) => c.kind !== "manual" && (c.status === "fail" || c.status === "warn"));
  const rest = checks.filter((c) => c.kind !== "manual" && c.status !== "pass" && !worth.includes(c)).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  const line = (c: Check) => (
    <Fold key={c.check_id} head={<>
      <span className={`status ${TONE[c.status] ?? "off"}`}>{WORD[c.status] ?? c.status}</span>
      <span className="grow one-line"><b>{c.kind.replaceAll("_", " ").replace(/^./, (x) => x.toUpperCase())}</b> <span className="small ink-2">{c.detail}</span></span>
    </>}>
      <p className="small" style={{ margin: 0 }}>{c.detail} <span className="muted">({c.check_id})</span></p>
    </Fold>);
  return (
    <div className="card" id="checks">
      <h3>Checks on the build in use</h3>
      <p className="ink-2" style={{ marginTop: 0 }}>
        {n("pass")} passed, {n("warn")} {n("warn") === 1 ? "warning" : "warnings"}, {n("skip")} skipped, {n("fail")} failed. A build that fails a check never goes live.
      </p>
      {worth.map(line)}
      {rest.length > 0 && <Fold head={<span className="grow">What the build counted and skipped <span className="small muted">{rest.length}</span></span>}>{rest.map(line)}</Fold>}
      {byEye && (
        <Fold head={<span className="grow">Figures to check by eye against the source sites</span>}>
          <ul className="small" style={{ margin: 0 }}>
            {byEye.detail.split("\n").map((l) => {
              const url = l.match(/https?:\/\/\S+/)?.[0];
              return <li key={l}>{url ? <>{l.replace(url, "")}<a href={url} target="_blank" rel="noreferrer">open</a></> : l}</li>;
            })}
          </ul>
        </Fold>)}
    </div>
  );
}
