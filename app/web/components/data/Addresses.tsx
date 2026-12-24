"use client";

import { useEffect, useState } from "react";
import Fold from "@/components/Fold";
import { api, type AddressCheck } from "@/lib/api";
import { timeText } from "@/lib/format";

// Data status > Needs a look: the weekly check that download addresses still answer, so a moved file shows up before
// its source is next due (a yearly source could otherwise fail unnoticed for months). One line per source; press it for the addresses.
export default function Addresses() {
  const [got, setGot] = useState<AddressCheck | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => {
    api.addressCheck().then(setGot).catch(() => setGot(null));
    api.sources().then((l) => setNames(Object.fromEntries(l.map((s) => [s.source_id, s.name])))).catch(() => {});
  }, []);
  if (!got || (!got.checked_at && !got.remembered)) return null;
  const gone = got.problems.filter((p) => p.gone);
  const down = got.problems.filter((p) => !p.gone);
  const line = (p: AddressCheck["problems"][number]) => {
    const bad = p.results.filter((r) => r.status !== "ok");
    return (
      <Fold key={p.source_id} head={<>
        <span className={`status ${p.gone ? "critical" : "warn"}`}>{p.gone ? "File gone" : "Not answering"}</span>
        <span className="grow"><b>{names[p.source_id] ?? p.source_id}</b> <span className="small muted">{bad.length} of {p.results.length} {p.results.length === 1 ? "address" : "addresses"}</span></span>
      </>}>
        <ul className="small" style={{ margin: 0 }}>{bad.map((r) => <li key={r.url}><code style={{ wordBreak: "break-all" }}>{r.url}</code> {r.note}</li>)}</ul>
      </Fold>);
  };
  return (
    <div className="card" id="addresses">
      <h3>Download addresses{gone.length ? ` (${gone.length} gone)` : ""}</h3>
      <p className="ink-2 small" style={{ marginTop: 0 }}>
        {got.checked_at
          ? `Checked ${timeText(got.checked_at)}: ${got.checked} sources not fetched that day were asked whether their files are still there.`
          : `${got.remembered} sources have addresses to check; the next refresh checks them.`}
        {got.every_days ? ` A refresh checks every ${got.every_days} days (Settings > Looking after the data).` : " The check is off in Settings."}
        {gone.length > 0 && " A source whose file is gone keeps its stored data, but its next download fails unless the site puts the file back: paste its lines into the project thread to have the address fixed."}
      </p>
      {got.checked_at && got.problems.length === 0 && <p className="small">Every address answered.</p>}
      {gone.map(line)}
      {gone.length > 0 && down.length > 0 ? (
        <Fold head={<span className="grow ink-2">{down.length} more did not answer that day, most often because the site was busy</span>}>{down.map(line)}</Fold>
      ) : down.map(line)}
    </div>
  );
}
