"use client";

// The Layers panel's spike choices: which layers on now are drawn as spikes (and the map's country
// figure), and how spikes look on every map (Settings > Maps keeps the same).

import { saveSettings, useSettings } from "@/lib/settings";
import { COUNTRY_SPIKE_LETTER, SPIKES } from "@/lib/spikes";
import type { LayerDef } from "@/lib/workspace";

// Turn one letter on or off in a panel's spike letters.
export const flipSpike = (sp: string, letter: string, on: boolean) =>
  on ? (sp.includes(letter) ? sp : sp + letter) : sp.split(letter).join("");

// The small "Spikes" switch beside a layer that can be drawn as spikes.
export function SpikeSwitch({ on, label, onChange }: { on: boolean; label: string; onChange: (on: boolean) => void }) {
  return (
    <button className={`small lp-spike${on ? " on" : ""}`} aria-pressed={on} onClick={() => onChange(!on)}
      title={on ? `${label}: drawn as spikes, height for the figure. Click for dots again` : `Draw ${label} as upright spikes, height for the figure, instead of dots`}>
      <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true"><path d="M1 9.5 L5 0.5 L9 9.5 Z" fill="currentColor" /></svg> Spikes
    </button>
  );
}

export default function SpikePick({ sp, on, hasFigure, onChange }: {
  sp: string; on: LayerDef[]; hasFigure: boolean; onChange: (sp: string) => void;
}) {
  const s = useSettings();
  const save = (p: Parameters<typeof saveSettings>[0]) => saveSettings(p).catch(() => undefined);
  const able = on.filter((m) => SPIKES[m.id]);
  const seg = <T extends string>(label: string, value: T, opts: [T, string, string?][], set: (v: T) => void) => (
    <div className="lp-carto-row">
      <span className="small muted">{label}</span>
      <div className="seg small" role="group" aria-label={label}>
        {opts.map(([v, l, t]) => <button key={v} className={value === v ? "on" : ""} aria-pressed={value === v} title={t} onClick={() => set(v)}>{l}</button>)}
      </div>
    </div>
  );
  const country = sp.includes(COUNTRY_SPIKE_LETTER);
  return (
    <div className="lp-section lp-carto">
      <div className="lp-label">Spikes instead of dots</div>
      {able.length ? able.map((m) => (
        <label key={m.letter} className="small lp-spike-row" title={`Height: ${SPIKES[m.id].what}`}>
          <input type="checkbox" checked={sp.includes(m.letter)} onChange={(e) => onChange(flipSpike(sp, m.letter, e.target.checked))} /> {m.label}
          <span className="muted"> (height: {SPIKES[m.id].what})</span>
        </label>
      )) : <p className="caption">Turn on a layer with figures (fighting, earthquakes, fires, big cities, power plants, ports...) to draw it as spikes.</p>}
      <label className="small lp-spike-row" title={hasFigure ? "One spike at each country's middle, as tall as its figure, over faded countries" : "Pick a figure for the map's colours first"}>
        <input type="checkbox" checked={country} disabled={!hasFigure && !country} onChange={(e) => onChange(flipSpike(sp, COUNTRY_SPIKE_LETTER, e.target.checked))} />
        {" "}The map&apos;s country figure, one spike per country{!hasFigure && <span className="muted"> (pick a figure first)</span>}
      </label>
      <label className="small lp-carto-row"><span className="muted">Tallest spike</span>
        <input type="range" min={40} max={300} step={10} value={s.map_spike_height} aria-label="Tallest spike, pixels"
          onChange={(e) => save({ map_spike_height: Number(e.target.value) })} /> <span className="muted">{s.map_spike_height} px</span>
      </label>
      <label className="small lp-carto-row"><span className="muted">Spike width</span>
        <input type="range" min={3} max={16} step={1} value={s.map_spike_width} aria-label="Spike width, pixels"
          onChange={(e) => save({ map_spike_width: Number(e.target.value) })} /> <span className="muted">{s.map_spike_width} px</span>
      </label>
      {seg<"0" | "1" | "2">("Join nearby", s.map_spike_join, [["0", "Off", "One spike for every point"], ["1", "Within 1°", "Points within about 100 km add up into one spike (fighting and fires)"], ["2", "Within 2°"]], (v) => save({ map_spike_join: v }))}
      {seg<"linear" | "sqrt">("Height", s.map_spike_scale, [["linear", "In proportion", "Twice the figure, twice as tall"], ["sqrt", "Square root", "Small figures show better; the tallest stands out less"]], (v) => save({ map_spike_scale: v }))}
      <label className="small"><input type="checkbox" checked={s.map_spike_label} onChange={(e) => save({ map_spike_label: e.target.checked })} /> Write the tallest spike&apos;s value on it</label>
      <p className="caption">Spikes stand straight up on the flat map and the globe; the tallest is always this height, so a spike&apos;s height compares it with the biggest in view. Hover or click a spike&apos;s foot for its details. Joining applies to fighting and fires. Look choices are shared by every map (Settings &gt; Maps).</p>
    </div>
  );
}
