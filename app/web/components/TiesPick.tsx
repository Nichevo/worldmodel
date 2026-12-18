"use client";
// The "Lines from a country" layer's choices (Settings map_ties_entity and map_ties_kind): which country, and what to draw.

import CountryChoice from "@/components/CountryChoice";
import { saveSettings, useSettings } from "@/lib/settings";
import { TIE_KINDS, useTies } from "@/lib/ties";

export default function TiesPick() {
  const s = useSettings();
  const entity = s.map_ties_entity || "NZL";
  const kind = s.map_ties_kind || "allies";
  const got = useTies(true, entity, kind);
  return (
    <div className="small">
      <CountryChoice value={entity} onChange={(id) => saveSettings({ map_ties_entity: id }).catch(() => undefined)} label="From" />
      <div className="seg" role="tablist" style={{ marginTop: 6, flexWrap: "wrap" }}>
        {TIE_KINDS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={kind === k} className={kind === k ? "on" : ""}
            onClick={() => saveSettings({ map_ties_kind: k }).catch(() => undefined)}>{label}</button>))}
      </div>
      {got && (
        <p className="caption">
          {got.ties.title}: {got.count}{got.ties.year ? ` (${got.ties.year})` : ""}. {got.ties.source}.
          {got.ties.notes.map((n) => ` ${n}`).join("")}
        </p>
      )}
    </div>
  );
}
