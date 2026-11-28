"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type SectorChoices, type SectorMeasureKey, type SectorShow } from "@/lib/api";
import { MEASURE_TEXT, ROUTES_LETTER, SHOW_HINT, SHOW_TEXT, hasRoutes, parseSector, sectorChoices, sectorOf, sectorOptions, switchSector } from "@/lib/sectorMap";

// The slim bar under a panel's toolbar when it shows a sector figure (picked under Sectors in
// the indicator drop-down): the sector or kind of goods, the stage, exports / imports / net /
// production, how to show it, and on a map the trade routes layer.
export default function SectorBar({ id, onChange, map, layers, onLayers }: {
  id: string; onChange: (id: string) => void;
  map: boolean; layers: string; onLayers: (letters: string) => void;
}) {
  const [c, setC] = useState<SectorChoices | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { sectorChoices(api.sectorChoices).then(setC).catch((e) => setError(String(e.message || e))); }, []);
  const p = parseSector(id);
  if (!p) return null;
  if (error) return <div className="sector-bar small error">{error}</div>;
  if (!c) return <div className="sector-bar small muted">Loading sectors…</div>;
  const opts = sectorOptions(c, p.item);
  const sector = sectorOf(c, p.item);
  const card = sector ? c.sectors.find((s) => s.id === sector) : null;
  const go = (patch: Parameters<typeof switchSector>[2]) => onChange(switchSector(c, id, patch));
  const side = p.measure === "m" ? "imports" : "exports";
  const routesOn = layers.includes(ROUTES_LETTER);
  return (
    <div className="sector-bar small" role="group" aria-label="Sector figure">
      <select value={p.kind === "h" ? p.item : `s_${sector ?? p.key}`} onChange={(e) => go({ item: e.target.value })} aria-label="Sector or kind of goods">
        {Object.entries(c.groups).map(([g, name]) => (
          <optgroup key={g} label={name}>
            {c.sectors.filter((s) => s.group === g).map((s) => <option key={s.id} value={`s_${s.id}`}>{s.name}</option>)}
          </optgroup>
        ))}
        <optgroup label="Kinds of goods (HS chapters)">
          {Object.entries(c.chapters).map(([cc, name]) => <option key={cc} value={`h_${cc}`}>{cc} {name}</option>)}
        </optgroup>
      </select>
      {card && card.stages.length > 1 && (
        <select value={p.item} onChange={(e) => go({ item: e.target.value })} aria-label="Stage">
          <option value={`s_${card.id}`}>All stages</option>
          {card.stages.map((st) => <option key={st.id} value={`t_${st.id}`}>{st.name}</option>)}
        </select>
      )}
      <div className="seg" role="group" aria-label="Measure">
        {(Object.keys(MEASURE_TEXT) as SectorMeasureKey[]).filter((m) => opts[m]).map((m) => (
          <button key={m} className={p.measure === m ? "on" : ""} aria-pressed={p.measure === m} onClick={() => go({ measure: m })}
            title={m === "net" ? "Exports minus imports: green sells more than it buys" : undefined}>{MEASURE_TEXT[m]}</button>
        ))}
      </div>
      <select value={p.show} onChange={(e) => go({ show: e.target.value as SectorShow })} aria-label="Show as" title={SHOW_HINT[p.show]}>
        {(opts[p.measure] ?? []).map((s) => <option key={s} value={s} title={SHOW_HINT[s]}>{SHOW_TEXT[s].replace("{side}", side)}</option>)}
      </select>
      {map && hasRoutes(id) && (
        <label title="Curved lines for the biggest routes, exporter to importer; click a country for only its own">
          <input type="checkbox" checked={routesOn}
            onChange={(e) => onLayers(e.target.checked ? layers + ROUTES_LETTER : layers.replace(ROUTES_LETTER, ""))} /> Routes
        </label>
      )}
      {sector && <Link href={`/sectors/${sector}`} className="muted">{card?.name ?? sector} page</Link>}
    </div>
  );
}
