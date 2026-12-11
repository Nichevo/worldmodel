"use client";

// Track record > Forecasters: your calls on yearly figures (Make a call… under any chart) against the app's,
// the experts', the team's and the AI's on the same figure and year, once the figure is out: who came closer.
import { useEffect, useState } from "react";
import { calls, num, type YouVs as Data } from "@/lib/calls";

export default function YouVs() {
  const [d, setD] = useState<Data | null>(null);
  useEffect(() => { calls.youVs().then(setD).catch(() => setD(null)); }, []);
  if (!d) return null;
  return (
    <div className="card">
      <h3>You against the others</h3>
      <p className="small muted">Your calls on a yearly figure (press <b>Make a call…</b> in any chart&apos;s menu) beside every other
        forecast of the same figure and year, once the real figure is out. Closer wins.</p>
      {!d.rows.length ? <p className="muted small">None settled yet. Make a call on a chart; it is checked when that year&apos;s figure arrives.</p> : (
        <>
          <div className="chips-row small">{d.tally.map((t) => (
            <span key={t.who} className="chip">vs {t.who}: you closer {t.you} of {t.n}{t.them ? `, they were ${t.them}` : ""}</span>))}</div>
          <table className="summary-table small">
            <thead><tr><th>Figure</th><th>You</th><th>Came</th><th>Others (closer?)</th></tr></thead>
            <tbody>{d.rows.map((r) => (
              <tr key={r.id}><td>{r.question}</td><td>{num(r.value, r.unit)}</td><td><b>{num(r.actual, r.unit)}</b></td>
                <td>{r.vs.map((v) => `${v.who} ${num(v.value, r.unit)}${v.closer === "you" ? " (you closer)" : v.closer === "them" ? " (they were closer)" : ""}`).join("; ") || "–"}</td></tr>))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
