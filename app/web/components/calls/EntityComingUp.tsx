"use client";

// A country page's "Coming up" strip: its open predictions across every topic (the app's, crowd sites',
// yours), furthest from the usual first, and how the calls on it have done so far.
import Link from "next/link";
import { useEffect, useState } from "react";
import CallCard from "@/components/calls/CallCard";
import { type Call, calls } from "@/lib/calls";

export default function EntityComingUp({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<{ calls: Call[]; hidden_weak: number; record: { total: number; right: number; wrong: number; waiting: number } } | null>(null);
  useEffect(() => { calls.entity(entity).then(setD).catch(() => setD(null)); }, [entity]);
  if (!d || (!d.calls.length && !d.record.total)) return null;
  const r = d.record;
  return (
    <section className="card entity-coming" id="coming-up" aria-label={`Coming up for ${name}`}>
      <div className="title-row"><h3 style={{ margin: 0 }}>Coming up for {name}</h3><span className="spacer" />
        {r.right + r.wrong > 0 && <span className="small muted">Calls on {name} so far: <span className="tone good">{r.right} right</span>, <span className="tone bad">{r.wrong} wrong</span></span>}
        <Link href={`/predictions?tab=back`} className="small">Look back</Link>
        <Link href={`/predictions?tab=coming`} className="small">All predictions</Link></div>
      {d.calls.length ? <div className="brief-calls-row">{d.calls.map((c) => <CallCard key={c.id} c={c} compact />)}</div>
        : <p className="muted small">Nothing open on {name} right now.</p>}
      {d.hidden_weak > 0 && <p className="caption">{d.hidden_weak} left out: graded no better than a simple guess (Settings &gt; Forecasts).</p>}
    </section>
  );
}
