"use client";
// The Alliances and blocs layer's choice of groups (Settings map_blocs): the first is filled, the rest outlined.
// The groups the map offers first come with their colours; any other group can be typed by its id.

import { useEffect, useState } from "react";
import { api, type MapBlocs } from "@/lib/api";
import { saveSettings, useSettings } from "@/lib/settings";
import { useMapMonth, monthLabel } from "@/lib/mapMonth";

export default function BlocPick() {
  const s = useSettings();
  const picked = (s.map_blocs || "nato").split(",").filter(Boolean);
  const { month } = useMapMonth();
  const [got, setGot] = useState<MapBlocs | null>(null);
  useEffect(() => {
    let live = true;
    api.mapBlocs(picked, month).then((b) => live && setGot(b)).catch(() => live && setGot(null));
    return () => { live = false; };
  }, [picked.join(","), month]); // eslint-disable-line react-hooks/exhaustive-deps
  const put = (ids: string[]) => saveSettings({ map_blocs: ids.slice(0, 8).join(",") || "nato" }).catch(() => undefined);
  const toggle = (id: string) => put(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);
  const first = (id: string) => put([id, ...picked.filter((x) => x !== id)]);
  const offered = got?.offered ?? [];
  return (
    <div className="bloc-pick small">
      <div className="row wrap" style={{ gap: 6 }}>
        {offered.map((o) => {
          const on = picked.includes(o.id);
          return (
            <label key={o.id} className={`lp-set${on ? " on" : ""}`} title={`${o.name}${o.from ? `, from ${o.from.slice(0, 4)}` : ""}${o.to ? ` to ${o.to.slice(0, 4)}` : ""}`}>
              <input type="checkbox" checked={on} onChange={() => toggle(o.id)} />
              <i className="lp-swatch" style={{ background: o.colour }} />{o.name}
              {on && picked[0] !== o.id && <button className="link small" onClick={(e) => { e.preventDefault(); first(o.id); }} title="Fill this one; the others are outlined">fill</button>}
            </label>
          );
        })}
      </div>
      {got && (
        <p className="caption">
          {monthLabel(month)}: {got.blocs.map((b, i) => `${b.name} ${b.members.length}${i === 0 ? " (filled)" : ""}`).join(", ")}.
          {" "}Suspended members are hatched. Membership dates checked up to {got.checked_until}.
        </p>
      )}
    </div>
  );
}
