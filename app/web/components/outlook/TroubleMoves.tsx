"use client";

// The Briefing's "Biggest forecast moves this week": up to five Trouble ahead figures that moved most in the last
// seven days, each with its main reason. Shown with the other prediction blocks (Settings > Forecasts > Predictions
// on the Briefing).
import Link from "next/link";
import { useEffect, useState } from "react";
import Flag from "@/components/Flag";
import { get } from "@/lib/api";
import { useSettings } from "@/lib/settings";
import { fmt } from "@/components/outlook/TroubleStory";

type Move = { entity: string; name: string; family: string; from: number; to: number; made_to: string; why: string };
const LABEL: Record<string, string> = { downturn: "economy shrinks next year", recession: "recession in 12 months", crisis: "CrisisWatch worse next month",
  coup: "coup attempt in 12 months", fighting: "deaths in fighting next month", quake: "big quake nearby next month" };

export default function TroubleMoves() {
  const s = useSettings();
  const [moves, setMoves] = useState<Move[] | null>(null);
  useEffect(() => { if (s.calls_briefing) get<{ moves: Move[] }>("/outlook/trouble", { since: 7 }).then((d) => setMoves(d.moves)).catch(() => setMoves(null)); }, [s.calls_briefing]);
  if (!s.calls_briefing || !moves?.length) return null;
  return (
    <section aria-label="Biggest forecast moves" style={{ margin: "8px 0 12px" }}>
      <h3 className="brief-group-head">Biggest forecast moves this week <Link href="/outlook?tab=trouble" className="small">Trouble ahead</Link></h3>
      <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
        {moves.slice(0, 5).map((m) => (
          <li key={`${m.entity}:${m.family}`}>
            <Link href={`/entity/${m.entity}`}><Flag id={m.entity} />{m.name}</Link>: {LABEL[m.family] ?? m.family}{" "}
            <b className={m.to > m.from ? "tone-bad" : "tone-good"}>{fmt(m.from, m.family)} → {fmt(m.to, m.family)}</b>
            {m.why ? <span className="muted"> · {m.why}</span> : null}
          </li>))}
      </ul>
    </section>
  );
}
