"use client";

import type { Settings } from "@/lib/api";
import { CITY3D_COLOURS, CITY3D_LEAST } from "@/lib/city3d";
import { saveSettings, useSettings } from "@/lib/settings";

// Cities you can open in 3D: the edges' colour, how big a city must be, and names (also in Settings > Inside a city).
export default function City3dPick() {
  const s = useSettings();
  return (
    <div className="lp-section">
      <div className="lp-label">Edge colour</div>
      <div className="chips-row">
        {(Object.entries(CITY3D_COLOURS) as [Settings["map_city3d_colour"], { label: string; hex: string }][]).map(([id, c]) => (
          <button key={id} className={`chip small${s.map_city3d_colour === id ? " on" : ""}`} aria-pressed={s.map_city3d_colour === id}
            onClick={() => saveSettings({ map_city3d_colour: id }).catch(() => undefined)}>
            <i style={{ background: c.hex, display: "inline-block", width: 10, height: 10, borderRadius: 5, marginRight: 4 }} />{c.label}</button>))}
      </div>
      <div className="row small" style={{ gap: 12, flexWrap: "wrap", marginTop: 4 }}>
        <label>Cities of at least{" "}
          <select value={s.map_city3d_least} onChange={(e) => saveSettings({ map_city3d_least: Number(e.target.value) }).catch(() => undefined)}>
            {CITY3D_LEAST.map(([n, t]) => <option key={n} value={n}>{t}</option>)}
            {!CITY3D_LEAST.some(([n]) => n === s.map_city3d_least) && <option value={s.map_city3d_least}>{s.map_city3d_least.toLocaleString()}</option>}
          </select>{" "}people</label>
        <label><input type="checkbox" checked={s.map_city3d_names !== false} onChange={(e) => saveSettings({ map_city3d_names: e.target.checked }).catch(() => undefined)} /> Names</label>
      </div>
      <p className="caption">Click a city to go inside it in 3D; its Back to the map button brings you back here. Filled cities also have figures for
        their suburbs, and show whatever their size once you zoom in.</p>
    </div>
  );
}
