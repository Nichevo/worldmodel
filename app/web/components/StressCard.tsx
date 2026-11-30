"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { openAsk } from "@/lib/ai";
import { partValue, stressApi, stressColour, type StressOne } from "@/lib/stress";

// A country's stress now: the score, its rank, each part on its 0-10 scale, and the parts
// that jumped this week.
export default function StressCard({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<StressOne | null>(null);
  useEffect(() => {
    let live = true;
    stressApi.one(entity).then((r) => live && setD(r)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [entity]);
  const r = d?.row;
  if (!d || !r) return null;
  return (
    <div className="card" id="stress">
      <div className="card-head">
        <h3>Stress now</h3>
        <CardAsk onAsk={() => openAsk({ title: `Stress now: ${name}`, entity, parts: [{ key: "stress", kind: "notes",
          label: "Our country stress now score (0-10) and its parts",
          text: `Score ${r.score} (#${r.rank} of ${d.of}), ${r.week_change >= 0 ? "+" : ""}${r.week_change} on a week before.\n`
            + d.parts.map((p) => `${p.name}: ${partValue(p.id, r.parts[p.id]?.value)} (${r.parts[p.id]?.score ?? 0}/10)`).join("\n")
            + (r.jumping.length ? `\nJumped this week: ${r.jumping.join(", ")}` : "") }] })} />
        <Link href={`/stress?pick=${entity}`} className="small">Every country →</Link>
      </div>
      <div className="stress-head">
        <span className="stress-score" style={{ color: stressColour(r.score) }}>{r.score.toFixed(1)}</span>
        <span className="small">out of 10 · #{r.rank} of {d.of} countries · {r.week_change > 0 ? "+" : ""}{r.week_change.toFixed(1)} on a week before
          {r.together && <span className="stress-flag" title={`${r.jumping.length} parts jumped this week`}>{r.jumping.length} jumping together</span>}</span>
      </div>
      <div className="stress-parts">
        {d.parts.map((p) => {
          const v = r.parts[p.id];
          const jumped = r.jumping.includes(p.id);
          return (
            <div key={p.id} className="stress-part" title={p.about}>
              <span className="small">{p.name}{jumped && <b style={{ color: "#c92a2a" }}> ↑ this week</b>}</span>
              <span className="stress-bar"><span style={{ width: `${(v?.score ?? 0) * 10}%`, background: stressColour(v?.score ?? 0) }} /></span>
              <span className="small muted">{partValue(p.id, v?.value ?? null)}</span>
            </div>
          );
        })}
      </div>
      <p className="small muted" style={{ marginTop: 6 }}>Our own score: each part on a 0-10 scale, equal weights (contract stress_now.yaml). Fighting and unrest to {d.fighting_to}; {d.window_days} days each. A rough signal to look closer, not a forecast.</p>
    </div>
  );
}
