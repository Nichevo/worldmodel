"use client";

import { useEffect, useState } from "react";
import { toast } from "@/lib/ai";
import type { Settings } from "@/lib/api";
import { DEFAULT_SETTINGS, saveSettings, useSettings } from "@/lib/settings";

// Settings > presets: Quiet (nothing collected while the app runs), Usual (the defaults for the same
// settings) and Everything on (every source, collector and watch). The list of changes is shown
// before anything is saved, and the old values are kept in this browser so Undo puts them back.
type Key = keyof Settings;

// What runs while the app is open: collectors, watches and background reading.
const BACKGROUND: Key[] = ["ships_collect", "planes_collect", "planes_world", "trains_collect", "openwaters_history", "ship_schedules",
  "ship_services", "emergency_checks", "weather_skill", "warning_signals_save", "event_forecasts_live", "landuse_nz_ready",
  "watch_fields", "watch_regions", "watch_regions_world", "price_outlook_fetch", "region_forecasts", "region_fill_daytime", "region_samples", "region_check_days", "region_weather_budget", "watch_plant_heat", "watch_meetings", "watch_night_lights", "watch_mines", "watch_crop_health",
  "watch_dark_ships", "watch_slicks", "watch_buildings", "watch_consents", "watch_disasters"] as Key[];

// Every on/off setting that fetches, collects or watches something.
function everything(): Key[] {
  return (Object.keys(DEFAULT_SETTINGS) as Key[]).filter((k) => typeof DEFAULT_SETTINGS[k] === "boolean"
    && /(_fetch|_collect|_live|^live_|^watch_|^crowd_|_daily$)/.test(String(k)));
}

const PRESETS: { id: string; name: string; text: string; patch: () => Partial<Settings> }[] = [
  { id: "quiet", name: "Quiet", text: "Nothing collected while the app runs: ships, planes, trains, satellite watches, weather scoring and warning signs off. Lighter on the PC and the network; refresh still fetches the sources.",
    patch: () => Object.fromEntries(BACKGROUND.filter((k) => k in DEFAULT_SETTINGS).map((k) => [k, false])) as Partial<Settings> },
  { id: "usual", name: "Usual", text: "The defaults for everything the other two change.",
    patch: () => Object.fromEntries([...new Set([...BACKGROUND, ...everything()])].filter((k) => k in DEFAULT_SETTINGS).map((k) => [k, DEFAULT_SETTINGS[k]])) as Partial<Settings> },
  { id: "all", name: "Everything on", text: "Every source, collector and watch on. Sources that need a key still wait for it.",
    patch: () => Object.fromEntries([...new Set([...BACKGROUND, ...everything()])].filter((k) => k in DEFAULT_SETTINGS).map((k) => [k, true])) as Partial<Settings> },
];
const UNDO = "worldmodel-settings-preset-undo";

export default function SettingsPresets() {
  const s = useSettings();
  const [picked, setPicked] = useState<string | null>(null);
  const [undo, setUndo] = useState<{ name: string; before: Partial<Settings> } | null>(null);
  useEffect(() => { try { setUndo(JSON.parse(localStorage.getItem(UNDO) || "null")); } catch { /* none */ } }, []);
  const preset = PRESETS.find((p) => p.id === picked);
  const changes = preset ? (Object.entries(preset.patch()) as [Key, unknown][]).filter(([k, v]) => s[k] !== v) : [];
  const apply = async () => {
    if (!preset) return;
    const before = Object.fromEntries(changes.map(([k]) => [k, s[k]])) as Partial<Settings>;
    await saveSettings(Object.fromEntries(changes) as Partial<Settings>);
    const u = { name: preset.name, before };
    try { localStorage.setItem(UNDO, JSON.stringify(u)); } catch { /* Undo only until the page is left */ }
    setUndo(u);
    setPicked(null);
    toast(`${preset.name}: ${changes.length} setting${changes.length === 1 ? "" : "s"} changed`);
  };
  const back = async () => {
    if (!undo) return;
    await saveSettings(undo.before);
    try { localStorage.removeItem(UNDO); } catch { /* fine */ }
    toast(`Put back the ${Object.keys(undo.before).length} settings ${undo.name} changed`);
    setUndo(null);
  };
  return (
    <div className="card set-presets">
      <div className="card-head">
        <b>Start from a preset</b>
        {undo && <button className="link small" onClick={back} title="Put back the settings as they were before the preset">Undo {undo.name}</button>}
      </div>
      <div className="preset-row">
        {PRESETS.map((p) => (
          <button key={p.id} type="button" className={`preset${picked === p.id ? " on" : ""}`} onClick={() => setPicked(picked === p.id ? null : p.id)}>
            <b>{p.name}</b><span className="small ink-2">{p.text}</span>
          </button>
        ))}
      </div>
      {preset && (
        <div className="preset-check small">
          {changes.length === 0 ? <p>Your settings are already like this.</p> : <>
            <p><b>{preset.name}</b> would change {changes.length} setting{changes.length === 1 ? "" : "s"}:{" "}
              {changes.slice(0, 40).map(([k, v]) => `${String(k)} ${s[k] ? "on" : "off"} → ${v ? "on" : "off"}`).join(", ")}{changes.length > 40 ? " …" : ""}.</p>
            <button className="primary" onClick={apply}>Apply</button>{" "}
          </>}
          <button onClick={() => setPicked(null)}>Cancel</button>
        </div>
      )}
    </div>
  );
}
