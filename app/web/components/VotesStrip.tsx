"use client";
// A strip at the top of a country's page: who leads its government, how often it votes with the
// countries and groups chosen in Settings (UN voting) at the UN General Assembly in the latest year,
// and the current wars it is in.

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type Voting } from "@/lib/api";
import { geo } from "@/lib/geopol";
import { termsOf, type Term } from "@/lib/parties";
import { useSettings } from "@/lib/settings";

export default function VotesStrip({ entity }: { entity: string }) {
  const s = useSettings();
  const [v, setV] = useState<Voting | null>(null);
  const [head, setHead] = useState<Term | null>(null);
  const [wars, setWars] = useState<{ id: string; name: string; role: string }[]>([]);
  useEffect(() => {
    let live = true;
    setV(null); setHead(null); setWars([]);
    api.voting(entity, s.voting_compare).then((d) => live && setV(d)).catch(() => undefined);
    api.events({ entities: [entity], kinds: ["leader"] }).then((r) => { if (!live) return; const t = termsOf(r, "government"); setHead(t[t.length - 1] ?? null); }).catch(() => undefined);
    geo.warsOf(entity).then((d) => live && setWars(d.wars)).catch(() => undefined);
    return () => { live = false; };
  }, [entity, s.voting_compare]);
  const latest = (v?.lines ?? []).filter((l) => l.id !== entity && l.points.length).map((l) => ({ id: l.id, name: l.name, at: l.points[l.points.length - 1] }));
  const year = latest.length ? Math.max(...latest.map((l) => l.at[0])) : null;
  if (!head && !latest.length && !wars.length) return null;
  const tone = (p: number) => (p >= 75 ? "#2b8a3e" : p >= 50 ? "#868e96" : "#c92a2a");
  return (
    <div className="card small votes-strip" style={{ display: "flex", flexWrap: "wrap", gap: "6px 18px", alignItems: "baseline", padding: "8px 12px" }}>
      {head && <span>Head of government: <b>{head.leader}</b>{head.party && head.party !== "No party" ? ` (${head.party})` : ""}, since {head.from.slice(0, 4)}</span>}
      {latest.length > 0 && (
        <span title="Share of recorded UN General Assembly votes on which both voted the same way (Voeten et al.); choose who in the UN voting card">
          Votes with at the UN{year ? ` (${year})` : ""}:{" "}
          {latest.map((l, i) => (
            <span key={l.id}>{i ? " · " : ""}{l.name} <b style={{ color: tone(l.at[1]) }}>{Math.round(l.at[1])}%</b>{l.at[0] !== year ? ` (${l.at[0]})` : ""}</span>
          ))}
          {" "}<a href="#voting" className="muted">more</a>
        </span>
      )}
      {wars.length > 0 && (
        <span>In wars now: {wars.map((w, i) => <span key={w.id}>{i ? ", " : ""}<Link href={`/wars?c=${w.id}`}>{w.name}</Link>{w.role ? ` (${w.role})` : ""}</span>)}</span>
      )}
    </div>
  );
}
