"use client";

// The map's Crops and animals layer: the Layers panel's choices (what to show, the picked crops and animals,
// shading) and the card for a clicked square (everything grown and kept there).

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import {
  FARM_MAX_PICK, PICK_COLOURS, farmAmount, farmCaption, farmChoices, farmOptions, farmSquare, farmToken,
  type FarmChoices, type FarmMode, type FarmOptions, type FarmShade, type FarmSquare,
} from "@/lib/farm";

export function useFarmChoices(on: boolean): FarmChoices | null {
  const [got, setGot] = useState<FarmChoices | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    farmChoices().then((c) => live && setGot(c)).catch(() => live && setGot(null));
    return () => { live = false; };
  }, [on]);
  return on ? got : null;
}

export default function FarmPick({ token, onChange }: { token: string; onChange: (fa: string) => void }) {
  const o = farmOptions(token);
  const c = useFarmChoices(true);
  const [find, setFind] = useState("");
  const set = (p: Partial<FarmOptions>) => onChange(farmToken({ ...o, ...p }));
  const all = useMemo(() => [...(c?.crops ?? []), ...(c?.animals ?? [])], [c]);
  const flip = (id: string) => {
    const on = o.items.includes(id);
    const items = on ? o.items.filter((x) => x !== id) : [...o.items, id].slice(-FARM_MAX_PICK);
    if (items.length) set({ items });
  };
  const seg = <T extends string>(label: string, value: T, opts: [T, string, string?][], put: (v: T) => void) => (
    <div className="lp-carto-row">
      <span className="small muted">{label}</span>
      <div className="seg small" role="group" aria-label={label}>
        {opts.map(([v, l, t]) => <button key={v} className={value === v ? "on" : ""} aria-pressed={value === v} title={t} onClick={() => put(v)}>{l}</button>)}
      </div>
    </div>
  );
  const q = find.trim().toLowerCase();
  const chip = (x0: { id: string; name: string; colour: string }) => {
    const at = o.items.indexOf(x0.id);
    const x = at >= 0 ? { ...x0, colour: PICK_COLOURS[at] } : x0; // picked: its colour on the map
    return (
    <button key={x.id} className={`chip kind${o.items.includes(x.id) ? "" : " off"}`} style={{ borderLeftColor: x.colour, textDecoration: "none" }}
      aria-pressed={o.items.includes(x.id)} onClick={() => flip(x.id)}
      title={o.items.includes(x.id) ? `Take ${x.name} off` : o.items.length >= FARM_MAX_PICK ? `Add ${x.name} (the first picked goes)` : `Add ${x.name}`}>
      <i style={{ background: x.colour }} /> {x.name}
    </button>
    );
  };
  const shown = (list: typeof all) => list.filter((x) => (q ? x.name.toLowerCase().includes(q) : true));
  return (
    <div className="lp-section lp-carto">
      <div className="lp-label">Crops and animals: what to show</div>
      {seg<FarmMode>("Show", o.mode, [["pick", "Pick and compare", "Up to eight crops or animals, in strong colours by the order picked; each square takes the colour of the strongest"],
        ["crops", "Top crop", "The crop on most of each square's farmland"], ["animals", "Top animal", "The farm animal with the most livestock units in each square"]],
      (mode) => set({ mode }))}
      {o.mode === "pick" && (
        <>
          <div className="small muted">Picked ({o.items.length} of {FARM_MAX_PICK})</div>
          <div className="chips-row">{o.items.map((id) => all.find((x) => x.id === id)).filter((x): x is NonNullable<typeof x> => !!x).map(chip)}</div>
          <input type="search" className="small" placeholder="Find a crop or animal" value={find} onChange={(e) => setFind(e.target.value)} aria-label="Find a crop or animal" />
          {c && (
            <>
              <div className="small muted" style={{ marginTop: 6 }}>Animals</div>
              <div className="chips-row">{shown(c.animals).filter((x) => !o.items.includes(x.id)).map(chip)}</div>
              {c.crops.length > 0 && <div className="small muted">Crops, most land worldwide first</div>}
              <div className="chips-row">{shown(c.crops).filter((x) => !o.items.includes(x.id)).slice(0, q ? 44 : 16).map(chip)}</div>
              {!q && c.crops.length > 16 && <p className="caption">Type to find the other {c.crops.length - 16} crops.</p>}
            </>
          )}
        </>
      )}
      {seg<FarmShade>("Shade", o.shade, [["share", "By amount", "Stronger colour where there is more; thin squares fade"], ["flat", "Just the winner", "Every square that shows, at one strength"]],
        (shade) => set({ shade }))}
      {c?.note && <p className="small error">{c.note}</p>}
      <p className="caption">{farmCaption(o)} Click a square for everything grown and kept there (shift-click: the country). Crops: {c?.sources?.crops ?? "MapSPAM 2020 (IFPRI)"}. Animals: {c?.sources?.animals ?? "FAO GLW 4, 2020"}. Modelled from census figures, so a square is a good guess rather than a count.</p>
    </div>
  );
}

// The card for a clicked square.
export function FarmCard({ point, onClose }: { point: [number, number]; onClose: () => void }) {
  const [got, setGot] = useState<FarmSquare | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setGot(null); setError(null);
    farmSquare(point[1], point[0]).then((g) => live && setGot(g)).catch((e) => live && setError(String(e?.message ?? e)));
    return () => { live = false; };
  }, [point]);
  const table = (title: string, rows: FarmSquare["crops"], n: number) => rows.length ? (
    <>
      <div className="small muted" style={{ marginTop: 6 }}>{title}</div>
      <table className="small" style={{ width: "100%" }}><tbody>
        {rows.slice(0, n).map((r) => (
          <tr key={r.id} title={r.of_busiest !== null ? `${Math.round(r.of_busiest * 100)}% as dense as its busiest places` : undefined}>
            <td><i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 2, background: r.colour, marginRight: 5 }} />{r.name}</td>
            <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{farmAmount(r.amount, r.unit)}</td>
          </tr>))}
      </tbody></table>
      {rows.length > n && <div className="caption">and {rows.length - n} more</div>}
    </>
  ) : null;
  return (
    <div className="wx-card" onMouseDown={(e) => e.stopPropagation()} onWheel={(e) => e.stopPropagation()}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
        <b>Crops and animals here</b>
        <button className="link small" onClick={onClose} aria-label="Close">Close</button>
      </div>
      {error && <p className="error small">This square did not load: {error}</p>}
      {!got && !error && <p className="small muted">Reading…</p>}
      {got && !got.loaded && <p className="small">Not loaded yet: a refresh downloads the crop and livestock grids.</p>}
      {got?.loaded && (
        <>
          <p className="small" style={{ margin: "4px 0" }}>
            The {got.km2?.toLocaleString()} km² square at {Math.abs(got.lat ?? 0).toFixed(2)}°{(got.lat ?? 0) < 0 ? "S" : "N"},{" "}
            {Math.abs(got.lon ?? 0).toFixed(2)}°{(got.lon ?? 0) < 0 ? "W" : "E"}
            {got.country ? <> in <Link href={`/entity/${got.country.id}`}>{got.country.name}</Link></> : null}
            {got.has_crops ? `, about ${Math.round((got.farmed_share ?? 0) * 100)}% under crops` : ""}.
          </p>
          {table("Crops, land each takes (MapSPAM 2020)", got.crops, 8)}
          {table("Farm animals (FAO GLW 4, 2020)", got.animals, 6)}
          {!got.crops.length && !got.animals.length && <p className="small muted">No crops or farm animals recorded in this square.</p>}
          {got.country && <p className="small" style={{ marginTop: 6 }}><Link href={`/land?tab=crops&country=${got.country.id}`}>Top crops by country</Link></p>}
          <p className="caption">Modelled: census figures spread over the farmland seen from space, so a square is a good guess rather than a count.</p>
        </>
      )}
    </div>
  );
}
