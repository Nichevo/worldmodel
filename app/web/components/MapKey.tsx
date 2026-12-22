"use client";

// The map's key card (bands, layers, fuels and land use, clickable), its colour legend and the planes'
// colour key: split out of WorldMap.tsx, which uses them.
import { useEffect, useRef, useState } from "react";
import { compact } from "@/lib/format";
import type { Settings } from "@/lib/api";
import { saveSettings } from "@/lib/settings";
import { CLIMB_COLOURS, HEIGHT_STOPS, SPEED_STOPS } from "@/lib/mapIcons";
import { LAND_USE } from "@/lib/siteOutlines";
import { FUEL_COLOURS, OTHER_FUEL } from "@/lib/fuels";
import { MINE_METALS } from "@/lib/mines";
import type { MapKey, Scale } from "@/components/WorldMap";
import ResearchNote from "@/components/ResearchNote";

/** Which colour band a value falls in. */
export const bandOf = (scale: Scale, v: number) => scale.breaks.filter((b) => v >= b).length;

// The map page's key: a card in the map's corner (or a chip when folded). Bands, layers and fuels can be clicked.
export function KeyCard({ k, scale, unit, values, legend, fuelsShown, fuels, setFuels, metalsShown, metals, setMetals, landUse, landUseHidden, focus, setFocus, setPreview, notes }: {
  k: MapKey; scale: Scale | null; unit: string; values: { entity_id: string; value: number }[];
  legend: { label: string; color: string; shape: "dot" | "ring" | "outline" }[]; fuelsShown: boolean;
  fuels: string[]; setFuels: (f: string[]) => void; metalsShown: boolean; metals: string[]; setMetals: (m: string[]) => void; landUse: boolean; landUseHidden: string[]; focus: number[]; setFocus: (f: number[]) => void;
  setPreview: (b: number | null) => void; notes: string[];
}) {
  const [info, setInfo] = useState(false);
  const [menu, setMenu] = useState<string | null>(null);
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => { if (!(e.target as HTMLElement).closest(".key-menu, .key-layer")) setMenu(null); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);
  useEffect(() => {
    if (!focus.length) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setFocus([]); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [focus.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const bands = scale && scale.colors.length ? scale.colors.slice(0, scale.breaks.length + 1) : [];
  const inBand = (b: number) => b === -1 ? [] : values.filter((v) => bandOf(scale!, v.value) === b).map((v) => v.entity_id);
  const picked = focus.flatMap(inBand);
  const range = (b: number) => {
    if (b === -1) return "no data";
    const lo = b === 0 ? null : scale!.breaks[b - 1];
    const hi = b < scale!.breaks.length ? scale!.breaks[b] : null;
    return lo === null ? `under ${compact(hi!)}` : hi === null ? `${compact(lo)} and over` : `${compact(lo)} to ${compact(hi)}`;
  };
  const pick = (b: number, add: boolean) => setFocus(add ? (focus.includes(b) ? focus.filter((x) => x !== b) : [...focus, b])
    : focus.length === 1 && focus[0] === b ? [] : [b]);
  const hiddenCount = k.layers.filter((l) => l.hidden).length;

  if (!k.open) {
    return (
      <button className="key-chip" onClick={() => k.onOpen(true)} title="Open the map's key (K)" aria-label="Open the map's key">
        <b>Key</b>
        {bands.length > 0 && <span className="key-mini">{bands.map((c, i) => <i key={i} style={{ background: c }} />)}</span>}
        {k.layers.length > 0 && <span className="muted">{k.layers.length} layer{k.layers.length === 1 ? "" : "s"}{hiddenCount ? `, ${hiddenCount} hidden` : ""}</span>}
        {focus.length > 0 && <span className="muted">· {picked.length} picked</span>}
        <span aria-hidden="true">▴</span>
      </button>
    );
  }
  return (
    <div className="key-card" ref={card} role="group" aria-label="Map key">
      <div className="key-head">
        <b>Key</b><span className="muted key-title">{k.title}</span>
        <span className="spacer" />
        {k.info && <button className={`key-btn${info ? " on" : ""}`} aria-pressed={info} onClick={() => setInfo(!info)} title="Where the figures come from">i</button>}
        <button className="key-btn" onClick={() => k.onOpen(false)} title="Fold the key away (K)" aria-label="Fold the key away">–</button>
      </div>
      {info && k.info && <div className="key-info">{k.info}</div>}
      {bands.length > 0 && (
        <div className="key-scale">
          <div className="key-ramp" onMouseLeave={() => setPreview(null)}>
            {bands.map((c, i) => (
              <button key={i} className={`key-band${focus.length && !focus.includes(i) ? " dim" : ""}${focus.includes(i) ? " on" : ""}`}
                onMouseEnter={() => setPreview(i)} onFocus={() => setPreview(i)} onBlur={() => setPreview(null)}
                onClick={(e) => pick(i, e.shiftKey)} aria-pressed={focus.includes(i)}
                title={`${range(i)}: ${inBand(i).length} countries. Click to show only these; shift-click to add bands.`}>
                <i style={{ background: c }} /><span>{i === 0 ? "" : compact(scale!.breaks[i - 1])}</span>
              </button>
            ))}
            <span className="key-unit">{unit === "percent" ? "%" : unit}{k.unitHelp}</span>
            <button className={`key-band nodata${focus.includes(-1) ? " on" : ""}`} onClick={(e) => pick(-1, e.shiftKey)} aria-pressed={focus.includes(-1)}
              onMouseEnter={() => setPreview(-1)} onMouseLeave={() => setPreview(null)}
              title="Click to show which countries have no figure (drawn dark)"><i /><span>no data</span></button>
          </div>
          {focus.length > 0 && (
            <div className="key-picked small">
              {focus.includes(-1) && focus.length === 1 ? <>Countries with no figure drawn dark.</>
                : <><b>{picked.length} countries</b> {focus.filter((b) => b >= 0).sort((a, b) => a - b).map(range).join(", ")}</>}
              {" "}{k.onSelect && picked.length > 0 && <button className="link small" onClick={() => k.onSelect!(picked)}
                title="Make these the selected countries, so tables and charts follow">Select these</button>}
              {" "}<button className="link small" onClick={() => setFocus([])}>Clear</button>
            </div>
          )}
        </div>
      )}
      {k.layers.length > 0 && (
        <div className="key-layers">
          {k.layers.map((l) => (
            <span key={l.key} className={`key-layer${l.hidden ? " off" : ""}`}>
              <button className="key-name" onClick={() => k.onLayer(l.key, "toggle")} aria-pressed={!l.hidden}
                title={l.hidden ? `${l.label}: hidden for now. Click to show it again.` : `${l.label}: click to hide it for now (it stays on in Layers)`}>
                <i style={{ background: l.color }} />{l.label}
              </button>
              <button className="key-more" onClick={() => setMenu(menu === l.key ? null : l.key)} aria-label={`More for ${l.label}`} aria-expanded={menu === l.key}>⋯</button>
              {l.id && <ResearchNote at={`layer.${l.id}`} label="Research" />}
            </span>
          ))}
          {(() => { const l = k.layers.find((x) => x.key === menu); if (!l) return null; return (
            <span className="key-menu" role="menu">
              <b className="small">{l.label}</b>
              <button className="link" onClick={() => { k.onLayer(l.key, "toggle"); setMenu(null); }}>{l.hidden ? "Show again" : "Hide for now"}</button>
              <button className="link" onClick={() => { k.onLayer(l.key, "only"); setMenu(null); }}>Only this layer</button>
              {hiddenCount > 0 && <button className="link" onClick={() => { k.onLayer(l.key, "all"); setMenu(null); }}>Show all layers</button>}
              <button className="link" onClick={() => { k.onLayer(l.key, "settings"); setMenu(null); }}>Its settings in Layers…</button>
              {l.details && <a href={l.details}>Details: by country</a>}
            </span>); })()}
        </div>
      )}
      {k.extra}
      {legend.length > 0 && (
        <div className="key-extra legend overlays">
          {legend.map((l, i) => (
            <span key={`${i}-${l.label}`} className="step">
              <i className={l.shape === "dot" ? "dot" : l.shape === "ring" ? "dot ring" : "outline"}
                style={l.shape === "dot" ? { background: l.color } : { borderColor: l.color }} />
              {l.label}
            </span>
          ))}
        </div>
      )}
      {fuelsShown && (
        <div className="key-fuels" title="Power plants by fuel: click one to show only it, shift-click to add more">
          {[...FUEL_COLOURS, ["Other", OTHER_FUEL] as [string, string]].map(([f, c]) => {
            const on = !fuels.length || fuels.includes(f);
            return (
              <button key={f} className={`key-fuel${on ? "" : " off"}${fuels.includes(f) ? " on" : ""}`} aria-pressed={fuels.includes(f)}
                onClick={(e) => setFuels(e.shiftKey ? (fuels.includes(f) ? fuels.filter((x) => x !== f) : [...fuels, f]) : fuels.length === 1 && fuels[0] === f ? [] : [f])}>
                <i style={{ background: c }} />{f}
              </button>
            );
          })}
          {fuels.length > 0 && <button className="link small" onClick={() => setFuels([])}>All fuels</button>}
        </div>
      )}
      {metalsShown && (
        <div className="key-fuels" title="Big mines by main metal: click one to show only it, shift-click to add more">
          <span className="key-sub small muted">Mines</span>
          {MINE_METALS.map(([m, name, c]) => {
            const on = !metals.length || metals.includes(m);
            return (
              <button key={m} className={`key-fuel${on ? "" : " off"}${metals.includes(m) ? " on" : ""}`} aria-pressed={metals.includes(m)}
                onClick={(e) => setMetals(e.shiftKey ? (metals.includes(m) ? metals.filter((x) => x !== m) : [...metals, m]) : metals.length === 1 && metals[0] === m ? [] : [m])}>
                <i style={{ background: c }} />{name}
              </button>
            );
          })}
          {metals.length > 0 && <button className="link small" onClick={() => setMetals([])}>All metals</button>}
        </div>
      )}
      {landUse && (() => {
        // The Land use (from the map) layer's kinds, each in its colour; clicking one hides or shows
        // it (the same setting as the chips in Layers), shift-click shows only that kind.
        const save = (v: string[]) => saveSettings({ map_landuse_hidden: v.join(",") }).catch(() => undefined);
        return (
          <div className="key-fuels key-landuse" role="group" aria-label="Land use kinds">
            <span className="key-sub small muted">Land use</span>
            {LAND_USE.map((u) => {
              const off = landUseHidden.includes(u.id);
              return (
                <button key={u.id} className={`key-fuel${off ? " off" : ""}`} aria-pressed={!off}
                  title={`${u.label}: ${u.kinds.join(", ").replace(/_/g, " ")}. ${off ? "Hidden: click to show." : "Click to hide."} Shift-click to show only this kind.`}
                  onClick={(e) => save(e.shiftKey ? LAND_USE.map((x) => x.id).filter((x) => x !== u.id)
                    : off ? landUseHidden.filter((x) => x !== u.id) : [...landUseHidden, u.id])}>
                  <i style={{ background: u.color }} />{u.label}
                </button>
              );
            })}
            {landUseHidden.length > 0 && <button className="link small" onClick={() => save([])}>Show all kinds</button>}
          </div>
        );
      })()}
      {notes.length > 0 && <div className="key-notes small muted">{notes.join(" · ")}</div>}
    </div>
  );
}

export function Legend({ scale, unit }: { scale: Scale; unit: string }) {
  if (!scale.colors.length) return null;
  const labels = ["", ...scale.breaks.map((b) => compact(b))];
  return (
    <div className="legend" aria-label="Map legend">
      {scale.colors.slice(0, scale.breaks.length + 1).map((c, i) => (
        <div className="step" key={i}>
          <div className="bar" style={{ background: c }} />
          <span>{i === 0 ? "" : `${labels[i]}`}</span>
        </div>
      ))}
      <span className="muted" style={{ marginLeft: 8 }}>{unit === "percent" ? "%" : unit}</span>
      <span className="nodata"><span /> no data</span>
    </div>
  );
}
// Under the live layers' status: what the planes' colour shows, with its scale, and a switch.
export function PlaneColourKey({ by, set }: { by: Settings["plane_colour_by"]; set: (v: Settings["plane_colour_by"]) => void }) {
  const stops = by === "height" ? HEIGHT_STOPS : by === "speed" ? SPEED_STOPS : null;
  const max = stops ? stops[stops.length - 1][0] : 1;
  return (
    <div className="plane-colour-key">
      <label className="small">Planes coloured by{" "}
        <select value={by} onChange={(e) => set(e.target.value as Settings["plane_colour_by"])} aria-label="Colour planes by">
          <option value="kind">kind</option><option value="height">height (m)</option><option value="speed">speed (km/h)</option><option value="climb">climb</option>
        </select></label>
      {stops && (
        <div className="ramp" aria-hidden="true">
          <i style={{ background: `linear-gradient(to right, ${stops.map(([v, c]) => `${c} ${(v / max) * 100}%`).join(", ")})` }} />
          <span>{[0, 0.25, 0.5, 0.75, 1].map((f) => f * max).map((v) => <b key={v} style={{ left: `${(v / max) * 100}%` }}>{v >= 1000 ? `${v / 1000}k` : v}</b>)}</span>
        </div>)}
      {by === "climb" && <span className="small"><i className="sw" style={{ background: CLIMB_COLOURS.up }} />climbing <i className="sw" style={{ background: CLIMB_COLOURS.level }} />level <i className="sw" style={{ background: CLIMB_COLOURS.down }} />descending</span>}
    </div>
  );
}
