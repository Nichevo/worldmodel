"use client";

import * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useState } from "react";
import { yl } from "@/lib/long";
import { LABEL_FONT } from "@/lib/mapfont";
import { escHtml, smooth, useOwnLayers, type LonLat, type OwnLayer } from "@/lib/mapOwn";
import { playWar, WAR_A, WAR_B, type War, type WarLand } from "@/lib/oldMaps";

// A past war told step by step on the history map: each side's moves as arrows that draw themselves,
// battles as crossed circles in the winner's colour, earlier battles as grey dots, a front line where
// that is what moved, and a card with what happened. The land in the two sides' colours is lib/oldMaps
// warAreas; the steps, Play and Back are WarBar, in the year bar's place.
const NONE = "#6b675e";
const sideColour = (s: "a" | "b" | null) => (s === "a" ? WAR_A : s === "b" ? WAR_B : NONE);

// The arrowheads and battle signs, drawn once at twice their size.
function draw(size: number, f: (g: CanvasRenderingContext2D) => void): ImageData {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d")!;
  f(g);
  return g.getImageData(0, 0, size, size);
}
const head = (col: string) => draw(48, (g) => {
  g.beginPath(); g.moveTo(24, 4); g.lineTo(42, 42); g.lineTo(24, 34); g.lineTo(6, 42); g.closePath();
  g.lineJoin = "round"; g.lineWidth = 6; g.strokeStyle = "#fff"; g.stroke(); g.fillStyle = col; g.fill();
});
const battle = (col: string) => draw(52, (g) => {
  g.beginPath(); g.arc(26, 26, 20, 0, 7); g.fillStyle = col; g.fill(); g.lineWidth = 5; g.strokeStyle = "#fff"; g.stroke();
  g.lineCap = "round"; g.lineWidth = 5; g.beginPath(); g.moveTo(18, 18); g.lineTo(34, 34); g.moveTo(34, 18); g.lineTo(18, 34); g.stroke();
});
const images = () => ({ "war-head-a": head(WAR_A), "war-head-b": head(WAR_B), "war-battle-a": battle(WAR_A), "war-battle-b": battle(WAR_B), "war-battle-n": battle(NONE) });

const text = (extra: object) => ({ "text-field": ["get", "name"], "text-font": LABEL_FONT, "text-size": 12.5, "text-variable-anchor": ["left", "right", "top", "bottom"],
  "text-justify": "auto", "text-max-width": 9, ...extra });
// Over the base map's own names, so the war's towns and battles keep theirs.
const own = (spec: object): OwnLayer => ({ spec: spec as maplibregl.LayerSpecification, top: true });
const LAYERS: OwnLayer[] = [
  // Land shaded by the front line where no state's borders are recorded: soft edges, cut to the coast by the map's own water.
  { sea: true, spec: { id: "ov-warground", type: "fill", source: "warground", paint: { "fill-color": ["get", "color"], "fill-opacity": 0.4, "fill-antialias": false } } },
  own({ id: "ov-warfront", type: "line", source: "warfront", layout: { "line-join": "round" }, paint: { "line-color": "#111111", "line-width": 2, "line-dasharray": [3, 2] } }),
  own({ id: "ov-warold", type: "circle", source: "warold", paint: { "circle-color": "#77746b", "circle-radius": 3.6, "circle-stroke-color": "#fff", "circle-stroke-width": 1 } }),
  own({ id: "ov-wartowns", type: "circle", source: "wartowns", paint: { "circle-color": "#fff", "circle-radius": 4, "circle-stroke-color": "#222", "circle-stroke-width": 1.6 } }),
  own({ id: "ov-warmoves-case", type: "line", source: "warmoves", layout: { "line-join": "round", "line-cap": "round" }, paint: { "line-color": "#fff", "line-width": 7 } }),
  own({ id: "ov-warmoves", type: "line", source: "warmoves", layout: { "line-join": "round", "line-cap": "round" }, paint: { "line-color": ["get", "color"], "line-width": 4.4 } }),
  own({ id: "ov-warheads", type: "symbol", source: "warheads", layout: { "icon-image": ["get", "icon"], "icon-rotate": ["get", "turn"], "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true } }),
  own({ id: "ov-warbattles", type: "symbol", source: "warbattles", layout: { "icon-image": ["get", "icon"], "icon-allow-overlap": true, ...text({ "text-radial-offset": 1.2, "text-optional": true }) },
    paint: { "text-color": ["get", "color"], "text-halo-color": "#fff", "text-halo-width": 2 } }),
  own({ id: "ov-wartowns-names", type: "symbol", source: "wartowns", layout: text({ "text-radial-offset": 0.7 }), paint: { "text-color": "#222", "text-halo-color": "#fff", "text-halo-width": 1.6 } }),
];

const fc = (features: GeoJSON.Feature[]): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features });
const point = (lon: number, lat: number, properties: GeoJSON.GeoJsonProperties): GeoJSON.Feature => ({ type: "Feature", geometry: { type: "Point", coordinates: [lon, lat] }, properties });
const merc = (lat: number) => (180 / Math.PI) * Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
// The first part of a line, by length.
function part(p: LonLat[], share: number): LonLat[] {
  const len = [0];
  for (let i = 1; i < p.length; i++) len.push(len[i - 1] + Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]));
  const want = len[len.length - 1] * share;
  const out: LonLat[] = [p[0]];
  for (let i = 1; i < p.length; i++) {
    if (len[i] <= want) { out.push(p[i]); continue; }
    const t = (want - len[i - 1]) / (len[i] - len[i - 1] || 1);
    out.push([p[i - 1][0] + (p[i][0] - p[i - 1][0]) * t, p[i - 1][1] + (p[i][1] - p[i - 1][1]) * t]);
    break;
  }
  return out;
}

export default function WarPlayer({ map, war, step, land }: { map: maplibregl.Map | null; war: War; step: number; land: WarLand }) {
  const st = war.steps[step];
  const last = step === war.steps.length - 1;
  const [drawn, setDrawn] = useState(1); // how much of each arrow is drawn
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setDrawn(1); return; }
    let raf = 0;
    const t0 = performance.now();
    const tick = (t: number) => {
      const k = Math.max(0.05, Math.min(1, (t - t0) / 1100));
      setDrawn(k);
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [war.id, step]);
  const still = useMemo(() => ({
    warground: fc(war.ground && land ? (["a", "b"] as const).map((k) => ({ type: "Feature", geometry: land[k], properties: { color: sideColour(k) } })) : []),
    warfront: fc(st.front ? [{ type: "Feature", geometry: { type: "LineString", coordinates: st.front }, properties: { label: "Front line, roughly" } }] : []),
    warold: fc(war.steps.slice(0, step).flatMap((s) => s.battles.map((b) => point(b.lon, b.lat, { label: `<b>${escHtml(b.name)}</b><br/>${escHtml(s.when)}` })))),
    wartowns: fc(war.towns.filter(([n]) => !st.battles.some((b) => b.name === n)).map(([name, lon, lat]) => point(lon, lat, { name }))),
    warbattles: fc(st.battles.map((b) => point(b.lon, b.lat, { name: b.name, icon: `war-battle-${b.won ?? "n"}`, color: sideColour(b.won),
      label: `<b>${escHtml(b.name)}</b><br/>${b.won ? `Won by ${escHtml(war[b.won].name)}` : "No clear winner"}` }))),
  }), [war, step, st, land]);
  // Arrows that end at a battle stop short of its sign.
  const lines = useMemo(() => st.moves.map((m) => {
    const line = smooth(m.line);
    const [x, y] = line[line.length - 1];
    const gap = (war.box[2] - war.box[0]) * 0.022;
    const len = line.reduce((n, p, i) => (i ? n + Math.hypot(p[0] - line[i - 1][0], p[1] - line[i - 1][1]) : 0), 0);
    const near = st.battles.some((b) => Math.hypot(b.lon - x, b.lat - y) < gap * 1.4);
    return { side: m.side, line: near && len > gap * 2 ? part(line, 1 - gap / len) : line };
  }), [st, war]);
  const moving = useMemo(() => {
    const cut = lines.map((l) => ({ side: l.side, line: part(l.line, drawn) }));
    return {
      warmoves: fc(cut.map((l) => ({ type: "Feature", geometry: { type: "LineString", coordinates: l.line }, properties: { color: sideColour(l.side), label: escHtml(war[l.side].name) } }))),
      warheads: fc(cut.filter((l) => l.line.length > 1).map((l) => {
        const [x, y] = l.line[l.line.length - 1];
        // The way it points: from a little way back, so the last tiny piece doesn't swing it.
        const back = part([...l.line].reverse(), 0.12);
        const [bx, by] = back[back.length - 1];
        return point(x, y, { icon: `war-head-${l.side}`, turn: (Math.atan2(x - bx, merc(y) - merc(by)) * 180) / Math.PI });
      })),
    };
  }, [lines, drawn, war]);
  useOwnLayers(map, true, { ...still, ...moving }, LAYERS, images);

  useEffect(() => { // the war's part of the world, clear of the card
    if (!map) return;
    const w = map.getContainer().clientWidth;
    const wideCard = w >= 700;
    map.fitBounds([[war.box[0], war.box[1]], [war.box[2], war.box[3]]], { duration: 900,
      padding: { left: 20, top: 20, bottom: 20, right: wideCard ? 375 : 20 } });
  }, [map, war.id]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <aside className="war-card" aria-label={war.name} aria-live="polite">
      <div className="war-head"><h3>{war.name}</h3><button className="small" onClick={() => playWar(null)} title="Back to the whole history map">Close</button></div>
      <p className="small muted">{st.when} · step {step + 1} of {war.steps.length}</p>
      <h4>{st.title}</h4>
      <p>{st.text}</p>
      {st.figures && <p className="war-figures">{st.figures}</p>}
      {last && <><h4>How it ended</h4><p>{war.end}</p></>}
      <div className="war-sides">
        {(["a", "b"] as const).map((k) => <div key={k} style={{ background: sideColour(k) }}><b>{war[k].name}</b>{war[k].who}</div>)}
      </div>
      <p className="small muted">Crossed circle: a battle, in the winner&apos;s colour (grey: no clear winner). Grey dot: an earlier battle. Arrows and front lines are approximate.
        {war.ground ? " No state's borders are recorded here for this year, so the land is shaded by the front line." : war.split ? " The land follows the front line." : " Borders: Cliopatria, by year."}</p>
      <p className="small">
        {st.wiki && <><a href={`https://en.wikipedia.org/wiki/${encodeURIComponent(st.wiki.replace(/ /g, "_"))}`} target="_blank" rel="noopener">More on this step</a> · </>}
        <a href={`https://en.wikipedia.org/wiki/${encodeURIComponent(war.wiki.replace(/ /g, "_"))}`} target="_blank" rel="noopener">The whole war on Wikipedia</a></p>
    </aside>
  );
}

// The war's steps under the map, with Back, Play and Next.
export function WarBar({ war, step }: { war: War; step: number }) {
  const [playing, setPlaying] = useState(false);
  const end = war.steps.length - 1;
  useEffect(() => {
    if (!playing) return;
    if (step >= end) { setPlaying(false); return; }
    const t = setTimeout(() => playWar(war, step + 1), 5500);
    return () => clearTimeout(t);
  }, [playing, step, war, end]);
  const go = (i: number) => { setPlaying(false); playWar(war, i); };
  return (
    <div className="hist-bar war-bar">
      <div className="hist-row">
        <b className="hist-year">{yl(war.steps[step].year)}</b>
        <button className="small" disabled={!step} onClick={() => go(step - 1)}>◀ Back</button>
        <button className="small" aria-pressed={playing} onClick={() => { if (playing) { setPlaying(false); return; } if (step >= end) playWar(war, 0); setPlaying(true); }}>{playing ? "❚❚ Stop" : "▶ Play"}</button>
        <button className="small" disabled={step >= end} onClick={() => go(step + 1)}>Next ▶</button>
        <button className="small" onClick={() => playWar(null)}>Close the war</button>
      </div>
      <div className="war-steps">
        {war.steps.map((s, i) => (
          <button key={i} aria-current={i === step ? "step" : undefined} onClick={() => go(i)}
            ref={i === step ? (el) => { const box = el?.parentElement; if (el && box) box.scrollLeft = el.offsetLeft - box.offsetLeft - 60; } : undefined}>
            <small>{s.when}</small>{s.title}</button>
        ))}
      </div>
    </div>
  );
}

// The card of a battle dot that belongs to one of the wars: what it is, its article, and Play this war.
export function warPopup(map: maplibregl.Map, mark: { lng: number; lat: number; label: string; href?: string }, hit: { war: War; step: number }) {
  const box = document.createElement("div");
  box.innerHTML = mark.label.replace(/<br\/><i>Click for[^<]*<\/i>/, "") + (mark.href ? `<br/><a href="${escHtml(mark.href)}" target="_blank" rel="noopener">Read more</a>` : "");
  const go = document.createElement("button");
  go.className = "small";
  go.style.cssText = "display:block;margin:6px 0 2px";
  go.textContent = `▶ Play this war: ${hit.war.name}`;
  box.querySelector("br")?.before(go); // straight under the name, so it is in sight on a low map
  if (!go.parentNode) box.appendChild(go);
  const pop = new maplibregl.Popup({ closeButton: true, maxWidth: "290px", offset: 8 }).setLngLat([mark.lng, mark.lat]).setDOMContent(box).addTo(map);
  go.onclick = () => { pop.remove(); playWar(hit.war, hit.step); };
}

// The War picker in the history toolbar.
export function WarPicker({ wars, at }: { wars: War[] | null; at: string | null }) {
  return (
    <label className="small" title="Follow a past war step by step: who held what, the moves and the battles">War <select value={at ?? ""} style={{ maxWidth: 190 }}
      onChange={(e) => playWar(wars?.find((w) => w.id === e.target.value) ?? null)}>
      <option value="">None</option>
      {(wars ?? []).map((w) => <option key={w.id} value={w.id}>{`${w.name}, ${w.from < 0 ? `${-w.from}–${-w.to} BC` : `${w.from}–${w.to}`}`}</option>)}
    </select></label>
  );
}
