"use client";

// Forecasts > Forecast health: for each kind of the app's forecasts, is it running, is it fresh, has it a
// back-test grade, and did the guard checks hold any back.
import Link from "next/link";
import { useEffect, useState } from "react";
import ScoreHelp from "@/components/calls/ScoreHelp";
import { calls, type HealthRow } from "@/lib/calls";
import { dayText } from "@/lib/format";

const BT: Record<HealthRow["backtest"], string> = { ready: "Ready", failed: "Failed", working: "Being worked out", none: "None yet" };

export default function Health() {
  const [d, setD] = useState<{ families: HealthRow[]; keeping: boolean; guards: boolean } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { calls.health().then(setD).catch((e) => setErr(String(e.message || e))); }, []);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const bad = d.families.filter((f) => !f.ok).length;
  return (
    <>
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>
        {bad ? `${bad} of ${d.families.length} kinds of forecast need a look.` : `All ${d.families.length} kinds of forecast look fine.`}
        {" "}Each row: when it last made a forecast, how many are open, waiting for their figures and checked, whether it has a back-test grade,
        and any held by the guard checks. {!d.keeping && <b>Saving forecasts is switched off in Settings &gt; Forecasts. </b>}
        {!d.guards && <b>Guard checks are switched off. </b>}
      </p>
      <div className="card table-wrap">
        <table className="summary-table">
          <thead><tr><th>Forecast</th><th>Last made</th><th className="num">Open</th><th className="num">Waiting</th><th className="num">Checked</th>
            <th>Back-test</th><th>Grades</th><th className="num">Held</th><th>What needs a look</th></tr></thead>
          <tbody>{d.families.map((f) => (
            <tr key={f.family} className={`health-row ${f.ok ? "ok" : "bad"}`}>
              <td>{f.who.replace("App · ", "")}</td>
              <td className="small">{f.last_made ? `${dayText(f.last_made)}${f.age_days !== null ? ` (${f.age_days} d)` : ""}` : "Never"}</td>
              <td className="num">{f.open}</td><td className="num">{f.waiting}</td><td className="num">{f.settled}</td>
              <td className={f.backtest === "failed" ? "tone bad" : ""}>{BT[f.backtest]}</td>
              <td className="small">{Object.entries(f.grades).map(([k, v]) => `${k} ${v}`).join(", ") || "–"}</td>
              <td className="num">{f.held || ""}</td>
              <td className="small">{f.problems.length ? f.problems.join(" · ") : "Fine"}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="caption">Back-tests are worked out in the background after each refresh (<Link href="/predictions?tab=record">Track record</Link>).
        A kind with no saved forecast usually lacks its figures (run refresh.bat) or is switched off in <Link href="/settings">Settings</Link>.</p>
      <ScoreHelp only={["Back-test and running record", "Held by the guard checks", "Grades"]} />
    </>
  );
}
