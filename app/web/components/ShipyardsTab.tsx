"use client";

// Satellite > Things I watch > Shipyards: the big yards, each checked every month from radar (which
// sees through cloud): hulls afloat at the yard's quays, possible launches and deliveries to mark
// Looks right / Wrong, new ships whose first signal came from the yard, and each check's pictures.

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import Grid from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { checkYard, markYard, yardDetail, type YardDetail, yardFile, yardList, type YardList, type YardRow } from "@/lib/shipyards";
import { dayText } from "@/lib/format";
import EntityName from "@/components/EntityName";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const when = (iso: string | null | undefined) => (iso ? dayText(iso) : "–");

function Spark({ s }: { s: { day: string; hulls: number }[] }) {
  if (s.length < 2) return null;
  const top = Math.max(1, ...s.map((x) => x.hulls));
  const w = 70, h = 18;
  const pts = s.map((x, i) => `${(i / (s.length - 1)) * w},${h - (x.hulls / top) * (h - 2) - 1}`).join(" ");
  return <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Hulls afloat ${s[0].day} to ${s[s.length - 1].day}`}>
    <polyline points={pts} fill="none" stroke="#0b7285" strokeWidth={1.4} /></svg>;
}

function YardCard({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const [d, setD] = useState<YardDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const load = () => yardDetail(id).then(setD).catch((e) => setErr(errText(e)));
  useEffect(() => { setD(null); load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <div className="card"><p className="error small">{err}</p></div>;
  if (!d) return <div className="card"><p className="muted small">Loading…</p></div>;
  const y = d.yard;
  const mark = (ev: string, said: "right" | "wrong" | "") => markYard(id, ev, said).then(() => { load(); onChanged(); }).catch((e) => setErr(errText(e)));
  const latest = d.checks[0];
  return (
    <div className="card" style={{ gridColumn: "1 / -1" }}>
      <div className="card-head">
        <h3><i className="dot-sw" style={{ background: y.colour }} /> {y.name}</h3>
        <span className="chips-row small">
          <Link href={`/?at=${y.lon},${y.lat},13&show=shipyards`}>On the map</Link>
          <Link href={`/spotting?tab=thennow&lon=${y.lon.toFixed(5)}&lat=${y.lat.toFixed(5)}&z=14`}>Then and now</Link>
          <button onClick={() => checkYard(id).then((r) => setNote(r.started ? "Checking now: come back in a few minutes." : "Another check is running; try again later."))}>Check now</button>
          <button onClick={onClose} aria-label="Close">×</button>
        </span>
      </div>
      <p className="small ink-2" style={{ marginTop: 0 }}>
        {[y.country, y.owner, y.builds, y.ha ? `${Math.round(y.ha)} ha` : "", y.navy ? "builds for a navy" : ""].filter(Boolean).join(" · ")}
      </p>
      <p className="small">Last check {when(d.last_check)}{d.next ? `, next about ${dayText(d.next)}` : ""}.{d.error ? <span className="error"> {d.error}</span> : null}{note ? <span className="muted"> {note}</span> : null}</p>
      {latest ? (
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
          {latest.files.map((f) => (
            <figure key={f} style={{ margin: 0, maxWidth: 420 }}>
              <img src={yardFile(id, latest.day, f)} alt={f === "radar.jpg" ? `Radar picture of ${y.name}, ${dayText(latest.day)}` : `Picture of ${y.name}`} style={{ width: "100%" }} />
              <figcaption className="caption">{f === "radar.jpg" ? `Radar, ${dayText(latest.day)}: steel shows bright, calm water dark` : "Newest clear picture (Sentinel-2)"}</figcaption>
            </figure>
          ))}
        </div>
      ) : <p className="muted small">Not checked yet.</p>}
      {d.events.length ? (
        <>
          <h4>Possible launches and deliveries</h4>
          <table className="small"><tbody>
            {d.events.slice(0, 30).map((e) => (
              <tr key={e.id}>
                <td>{dayText(e.day)}</td><td>{e.what}</td>
                <td className="chips-row">
                  <button className={e.mark === "right" ? "on" : ""} onClick={() => mark(e.id, e.mark === "right" ? "" : "right")}>Looks right</button>
                  <button className={e.mark === "wrong" ? "on" : ""} onClick={() => mark(e.id, e.mark === "wrong" ? "" : "wrong")}>Wrong</button>
                </td>
              </tr>
            ))}
          </tbody></table>
        </>
      ) : null}
      {d.ships.length ? (
        <>
          <h4>New ships first heard here</h4>
          <table className="small"><tbody>
            {d.ships.slice(0, 30).map((s) => <tr key={s.mmsi}><td>{s.first_seen}</td><td>{s.name ?? "No name yet"}</td><td className="muted">MMSI {s.mmsi}{s.length ? `, ${s.length} m` : ""}</td></tr>)}
          </tbody></table>
        </>
      ) : null}
      {d.checks.length > 1 ? (
        <>
          <h4>Checks</h4>
          <table className="small"><tbody>
            {d.checks.map((c) => (
              <tr key={c.day}><td>{dayText(c.day)}</td><td>{c.mask_ready ? `${c.hulls} hulls afloat` : "learning the yard's water"}</td>
                <td className="muted">{c.new ? `${c.new} new` : ""}{c.gone ? ` ${c.gone} gone` : ""}</td>
                <td>{c.files.map((f) => <a key={f} href={yardFile(id, c.day, f)} target="_blank" rel="noreferrer">{f.replace(".jpg", "")} </a>)}</td></tr>
            ))}
          </tbody></table>
        </>
      ) : null}
      <p className="caption">Hulls afloat are bright patches 60 m or longer on the yard&apos;s water in the radar picture; ships on building berths or in dry docks are on land and not counted.
        A new or gone hull is only possible: check the picture. {d.attribution}. Kept in {d.folder}.</p>
    </div>
  );
}

export default function ShipyardsTab() {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const [list, setList] = useState<YardList | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(params.get("yard"));
  const [q, setQ] = useState("");
  const [only, setOnly] = useState<"" | "typed" | "NZL" | "changed">("");
  const load = () => yardList().then(setList).catch((e) => setErr(errText(e)));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    const p = new URLSearchParams(params.toString());
    if (open) p.set("yard", open); else p.delete("yard");
    const next = `${path}?${p.toString()}`;
    if (next !== `${path}?${params.toString()}`) router.replace(next, { scroll: false });
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo(() => (list?.yards ?? []).filter((y: YardRow) =>
    (!q || `${y.name} ${y.country ?? ""} ${y.owner ?? ""} ${y.builds ?? ""}`.toLowerCase().includes(q.toLowerCase()))
    && (only !== "typed" || y.typed) && (only !== "NZL" || y.country === "NZL" || y.country === "AUS") && (only !== "changed" || (y.new ?? 0) + (y.gone ?? 0) > 0)), [list, q, only]);
  const marks: MapMark[] = shown.map((y) => ({ key: y.id, lng: y.lon, lat: y.lat, color: y.colour, r: 4 + Math.min(8, Math.sqrt(y.hulls ?? 0) * 2),
    hollow: y.hulls == null, label: `${y.name}${y.hulls != null ? `: ${y.hulls} hulls afloat` : ""}` }));
  const hr = list?.hit_rate;
  return (
    <Grid>
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        {list && !list.on ? <p className="small error">The shipyard watch is switched off (Settings &gt; Shipyards).</p> : null}
        <div className="chips-row small" style={{ flexWrap: "wrap", gap: 8 }}>
          <input type="search" placeholder="Find a yard, country or owner" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 220 }} aria-label="Find a yard" />
          {([["", "All yards"], ["typed", "Big yards typed in"], ["NZL", "New Zealand and Australia"], ["changed", "Changed at the last check"]] as const).map(([k, label]) => (
            <button key={k} className={`chip${only === k ? " on" : ""}`} aria-pressed={only === k} onClick={() => setOnly(k)}>{label}</button>
          ))}
          <b>{shown.length} of {list?.yards.length ?? 0} yards</b>
          {list?.working ? <span className="muted">Checking {list.working}…</span> : null}
          {hr && hr.right + hr.wrong > 0 ? <span className="muted">Your marks: {hr.right} looked right, {hr.wrong} wrong</span> : null}
        </div>
        {err && <p className="small error">{err}</p>}
        <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} marks={marks} look="satellite"
          onMark={(k) => { setOpen(k); return true; }} /></div>
        <p className="caption">Dots are coloured by country and sized by hulls afloat at the last check; hollow ones are not checked yet. Each yard is checked {list?.every ?? "monthly"}.</p>
      </div>
      {open && <YardCard id={open} onClose={() => setOpen(null)} onChanged={load} />}
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="table-scroll">
          <table className="small">
            <thead><tr><th>Yard</th><th>Country</th><th>Builds</th><th className="num">Hulls afloat</th><th>Over time</th><th>Last check</th><th>Next</th></tr></thead>
            <tbody>
              {shown.slice(0, 300).map((y) => (
                <tr key={y.id} className={open === y.id ? "on" : ""}>
                  <td><button className="link" onClick={() => setOpen(y.id)}>{y.name}</button>{y.typed ? "" : <span className="muted"> (OSM)</span>}</td>
                  <td><i className="dot-sw" style={{ background: y.colour }} /> <EntityName id={y.country} /></td>
                  <td className="muted">{y.builds ?? ""}</td>
                  <td className="num">{y.hulls ?? "–"}{y.new ? <span title="possible new hulls"> +{y.new}</span> : null}{y.gone ? <span title="possible hulls gone"> −{y.gone}</span> : null}</td>
                  <td><Spark s={y.series} /></td>
                  <td>{y.error ? <span className="error" title={y.error}>failed</span> : when(y.last_check)}</td>
                  <td className="muted">{y.next ? dayText(y.next) : "soon"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="caption">{list?.attribution}. Ship store first signals from aisstream and Open Waters. Pictures kept in {list?.folder}.</p>
      </div>
    </Grid>
  );
}
