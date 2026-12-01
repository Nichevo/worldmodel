"use client";

// The Briefing's prediction block: the app's five calls this month furthest from the usual, and what came
// due in the last week, each a hit or a miss. Settings > Forecasts can switch it off.
import Link from "next/link";
import { useEffect, useState } from "react";
import CallCard from "@/components/calls/CallCard";
import Flag from "@/components/Flag";
import { actualWords, type Back, type Call, calls, callWords } from "@/lib/calls";

export default function AppExpects() {
  const [d, setD] = useState<{ off?: boolean; expects: Call[]; came_due: Back; names: Record<string, string> } | null>(null);
  useEffect(() => { calls.briefing().then(setD).catch(() => setD(null)); }, []);
  if (!d || d.off || (!d.expects.length && !d.came_due.total)) return null;
  const cd = d.came_due;
  return (
    <section className="brief-calls" aria-label="Predictions">
      <div>
        <h3 className="brief-group-head">The app expects <Link href="/predictions?tab=coming" className="small">All coming up</Link></h3>
        {d.expects.length ? <div className="brief-calls-row">{d.expects.map((c) => <CallCard key={c.id} c={c} names={d.names} compact />)}</div>
          : <p className="muted small">Nothing this month far from the usual.</p>}
      </div>
      <div>
        <h3 className="brief-group-head">Came due this week <Link href="/predictions?tab=back" className="small">Look back</Link></h3>
        {cd.total ? (
          <>
            <p className="small"><span className="tone good"><b>{cd.right}</b> came true or inside range</span> · <span className="tone bad"><b>{cd.wrong}</b> missed</span>
              {cd.waiting > 0 && <> · <span className="muted">{cd.waiting} waiting for figures</span></>}</p>
            <ul className="brief-due-list">
              {cd.calls.filter((c) => c.result).slice(0, 4).map((c) => (
                <li key={c.id}><span className={`grade-chip ${c.result === "right" ? "proven" : "weak"}`}>{c.result === "right" ? "Right" : "Wrong"}</span>{" "}
                  {c.entity && <Flag id={c.entity} />} <Link href="/predictions?tab=back">{c.question}</Link>
                  <span className="muted small"> · said {callWords(c)}, came {actualWords(c)}</span></li>
              ))}
            </ul>
          </>
        ) : <p className="muted small">Nothing came due in the last 7 days.</p>}
      </div>
    </section>
  );
}
