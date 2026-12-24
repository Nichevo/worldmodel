"use client";

// Liner services learned from the port calls we saw (the API's shipservices.py): the Live page's
// Services tab, a ship's Service part (its loop, calls it probably made unheard, its likely next
// calls) and a port's "Services calling here". Everything guessed is marked estimated, with a chance.
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { get, send } from "@/lib/api";
import SpotMap from "@/components/SpotMap";

// A port's history page (as ShipSchedule's portHref, kept here so the two files don't import each other).
const portHref = (locode?: string | null, name?: string | null) => {
  const k = (t?: string | null) => (t ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  return `/live?tab=ports&port=${k(locode) || (k(name) ? `N${k(name)}` : "")}`;
};

export type Grade = "Strong" | "Fair" | "Weak";
type SPort = { id: string; name: string; country: string | null; locode: string | null; lon: number | null; lat: number | null; stay_h: number | null; to_next_days: number | null };
type SShip = { id: number; name: string | null; line: string | null; rounds: number | null; on_now: boolean; last_port: string | null; last_at: number | null };
export type Service = {
  id: string; name: string | null; lines: string[]; port_names: string[]; hub: string; round_days: number | null; every_days: number | null;
  often: string | null; ships_now: number; rounds: number; spread: number; score: number; grade: Grade; first_seen: number | null;
  last_seen: number; active: boolean; calls: number; ports: SPort[]; ships: SShip[]; lines_geo?: number[][][];
};
type Table = { services: Service[]; learned_at: number | null; ships_logged: number; calls_logged: number; since: number | null; not_seen_lately: number; on: boolean };
type Est = { port: string; name: string; country: string | null; chance: number; estimated: true };
type ShipServ = {
  service: Service | null; rounds: number | null; fit: number | null; calls_logged: number; since: number | null; learned_at: number | null; on: boolean;
  missed: (Est & { arrived: number; left: number; between: [string, string] })[];
  next: { calls: (Est & { arrive: number; leave: number; passed: boolean; there_now: boolean })[]; note: string | null; from?: { port: string; name: string | null; arrived: number; left: number | null } };
};
export type PortServ = {
  services: { id: string; name: string | null; lines: string[]; port_names: string[]; often: string | null; every_days: number | null; round_days: number | null;
    stay_h: number | null; ships_now: number; grade: Grade; score: number; active: boolean }[];
  coming: (Est & { id: number; ship: string | null; arrive: number; leave: number; there_now: boolean; service: string; service_name: string | null })[];
  missed: (Est & { id: number; ship: string | null; arrived: number; left: number; service: string })[];
};

const GRADE_COLOUR: Record<Grade, string> = { Strong: "#2b8a3e", Fair: "#e67700", Weak: "#868e96" };
const GRADE_HINT: Record<Grade, string> = {
  Strong: "Seen round the loop several times, by more than one ship, at a steady pace",
  Fair: "Seen round the loop a few times; the pattern may still change",
  Weak: "Only just seen twice round, or the round trips vary a lot: treat as a first guess",
};
export function GradePill({ g }: { g: Grade }) {
  const c = GRADE_COLOUR[g];
  return <span title={GRADE_HINT[g]} style={{ display: "inline-block", padding: "0 7px", borderRadius: 999, fontSize: "0.85em", fontWeight: 600, color: c,
    background: `color-mix(in srgb, ${c} 15%, transparent)`, whiteSpace: "nowrap" }}>{g}</span>;
}
const day = (t?: number | null) => (t ? new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "");
const dayYear = (t?: number | null) => (t ? new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "");
const pct = (x: number) => `${Math.round(x * 100)}%`;
const stay = (h?: number | null) => (h == null ? "—" : h >= 36 ? `${(h / 24).toFixed(1)} days` : `${Math.round(h)} h`);
const days = (d?: number | null) => (d == null ? "—" : `${d.toFixed(d < 10 ? 1 : 0)} days`);
export const serviceName = (s: { name: string | null; lines: string[]; port_names: string[] }) =>
  s.name ?? `${s.lines.length ? `${s.lines.join(" + ")} ` : ""}${s.port_names.slice(0, 3).join(" – ")}${s.port_names.length > 3 ? " …" : ""} loop`;
const EST = { fontStyle: "italic" } as const;
function Estimated({ chance }: { chance: number }) {
  return <span className="muted" style={EST} title="Estimated from the ship's usual loop, not seen">estimated, {pct(chance)} chance</span>;
}

// The loop as a strip: each port with its typical stay, the days at sea to the next under the arrow.
function LoopStrip({ s }: { s: Service }) {
  return (
    <div className="small" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 4, margin: "6px 0" }}>
      {s.ports.map((p, i) => (
        <span key={`${p.id}${i}`} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
          <Link href={portHref(p.locode, p.name)} style={{ border: "1px solid var(--border)", borderRadius: 6, padding: "2px 6px", textDecoration: "none" }}
            title={`Typical stay ${stay(p.stay_h)}`}><b>{p.name}</b>{p.id === s.hub ? <span className="muted"> · busiest</span> : null}<br /><span className="muted">stays {stay(p.stay_h)}</span></Link>
          <span className="muted" style={{ textAlign: "center", lineHeight: 1.1 }}>→<br />{days(p.to_next_days)}</span>
        </span>
      ))}
      <span className="muted">back to {s.ports[0]?.name}</span>
    </div>
  );
}

function ServiceDetail({ s, openShip }: { s: Service; openShip: (id: string) => void }) {
  const [geo, setGeo] = useState<number[][][] | null>(null);
  useEffect(() => {
    let live = true;
    get<{ lines: number[][][] }>(`/live/services/${encodeURIComponent(s.id)}`).then((x) => live && setGeo(x.lines)).catch(() => live && setGeo([]));
    return () => { live = false; };
  }, [s.id]);
  const placed = useMemo(() => s.ports.filter((p) => p.lon != null && p.lat != null), [s.ports]);
  const fc = useMemo<GeoJSON.FeatureCollection | null>(() => (geo ? {
    type: "FeatureCollection",
    features: [...geo.map((c) => ({ type: "Feature" as const, properties: { part: "path" }, geometry: { type: "LineString" as const, coordinates: c } })),
      ...placed.map((p) => ({ type: "Feature" as const, properties: { part: "end" }, geometry: { type: "Point" as const, coordinates: [p.lon as number, p.lat as number] } }))],
  } : null), [geo, placed]);
  return (
    <div style={{ padding: "4px 0 10px" }}>
      <LoopStrip s={s} />
      {placed.length > 0 && fc && <SpotMap lon={placed[0].lon as number} lat={placed[0].lat as number} lines={fc} label={placed[0].name} height={220} />}
      <p className="small" style={{ margin: "6px 0" }}>
        Round trip <b>{days(s.round_days)}</b>; {s.ships_now} ship{s.ships_now === 1 ? "" : "s"} on it now, so a ship {s.often ?? "now and then"}.
        Seen round {s.rounds} times since {dayYear(s.first_seen)}{s.spread ? `; round trips vary by about ${pct(s.spread)}` : ""}.
      </p>
      <table className="small"><thead><tr><th>Ship</th><th>Line</th><th className="num">Rounds seen</th><th>Last port call</th></tr></thead>
        <tbody>{s.ships.map((x) => (
          <tr key={x.id} onClick={() => openShip(String(x.id))} style={{ cursor: "pointer" }}>
            <td>{x.name ?? x.id}</td><td>{x.line ?? ""}</td><td className="num">{x.rounds ?? ""}</td>
            <td>{x.last_port ?? ""} <span className="muted">{day(x.last_at)}</span></td></tr>))}
        </tbody></table>
    </div>
  );
}

const GRADES: ["" | Grade, string][] = [["", "All"], ["Fair", "Fair and strong"], ["Strong", "Strong only"]];

export function ServicesTab({ openShip, initial = "" }: { openShip: (id: string) => void; initial?: string }) {
  const [t, setT] = useState<Table | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [grade, setGrade] = useState<"" | Grade>("");
  const [old, setOld] = useState(true);
  const [open, setOpen] = useState<string | null>(initial || null);
  const [busy, setBusy] = useState(false);
  const load = () => get<Table>("/live/services", { q, grade, old: old ? "true" : undefined }).then((x) => { setT(x); setErr(null); }).catch((e) => setErr(String(e.message ?? e)));
  useEffect(() => { const h = setTimeout(load, 250); return () => clearTimeout(h); }, [q, grade, old]); // eslint-disable-line react-hooks/exhaustive-deps
  const learn = () => { setBusy(true); send("POST", "/live/services/learn").then(load).catch((e) => setErr(String(e.message ?? e))).finally(() => setBusy(false)); };
  return (
    <section className="card">
      <div className="row" style={{ alignItems: "baseline", gap: 8 }}><h2 style={{ margin: 0 }}>{t ? `${t.services.length} loops learned` : "Loops learned"}</h2><span className="spacer" />
        <button className="small" onClick={learn} disabled={busy}>{busy ? "Learning…" : "Learn again now"}</button></div>
      <p className="caption">Container lines sail fixed loops: the same ports in the same order, a ship every week or so. These loops are learned from the port calls we saw,
        once a ship has sailed every leg twice, and they firm up slowly as more calls are kept. Ships on the same loop make one service. The typical stay and the days between ports
        are medians of what we saw. The grade is strict: Strong needs several rounds, more than one ship and steady round trips.</p>
      {t && <p className="small muted" style={{ margin: "4px 0" }}>
        {t.calls_logged.toLocaleString()} port calls by {t.ships_logged.toLocaleString()} cargo ships kept{t.since ? ` since ${dayYear(t.since)}` : ""}
        {t.learned_at ? `; last learned ${new Date(t.learned_at * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })} (every 6 hours)` : "; not learned yet (the first time 10 minutes after the app starts)"}.
        {!t.on && <> Learning is off, or ships or schedules aren&apos;t being kept (<Link href="/settings#keep-ships">Settings › Transport</Link>).</>}</p>}
      <div className="table-tools small" style={{ flexWrap: "wrap" }}>
        <input placeholder="Port, line or service" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter services" style={{ width: 200 }} />
        <span className="seg" role="group" aria-label="Grade">
          {GRADES.map(([g, l]) => <button key={l} className={g === grade ? "on" : ""} aria-pressed={g === grade} onClick={() => setGrade(g)}>{l}</button>)}
        </span>
        <label><input type="checkbox" checked={old} onChange={(e) => setOld(e.target.checked)} /> Not seen lately too{t?.not_seen_lately ? ` (${t.not_seen_lately})` : ""}</label>
        {t && <span className="muted">{t.services.length} services</span>}
      </div>
      {err && <p className="error">{err}</p>}
      {t && !t.services.length && <p className="small muted">No services learned yet{q || grade ? " that match" : ""}. A loop shows once a ship has been seen going round it twice,
        which takes a few weeks to a few months of port calls. Open Waters fills in earlier calls for ships it has history for (Settings › Transport).</p>}
      {t && t.services.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table className="small">
            <thead><tr><th>Service</th><th>Ports in order</th><th>How often</th><th className="num">Round trip</th><th className="num">Ships</th><th>Grade</th><th>Last seen</th></tr></thead>
            <tbody>{t.services.map((s) => (
              <FragmentRow key={s.id} s={s} open={open === s.id} toggle={() => setOpen(open === s.id ? null : s.id)} openShip={openShip} />
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function FragmentRow({ s, open, toggle, openShip }: { s: Service; open: boolean; toggle: () => void; openShip: (id: string) => void }) {
  return (
    <>
      <tr onClick={toggle} style={{ cursor: "pointer", opacity: s.active ? 1 : 0.6 }} aria-expanded={open}>
        <td><span aria-hidden>{open ? "▾" : "▸"}</span> {serviceName(s)}{s.name && s.lines.length ? <span className="muted"> · {s.lines.join(", ")}</span> : null}</td>
        <td>{s.port_names.join(" → ")}</td>
        <td>{s.often ?? "—"}</td><td className="num">{days(s.round_days)}</td><td className="num">{s.ships_now}{s.ships.length > s.ships_now ? <span className="muted"> of {s.ships.length}</span> : null}</td>
        <td><GradePill g={s.grade} /></td><td>{s.active ? day(s.last_seen) : <span className="muted">not lately ({day(s.last_seen)})</span>}</td>
      </tr>
      {open && <tr><td colSpan={7}><ServiceDetail s={s} openShip={openShip} /></td></tr>}
    </>
  );
}

// A ship's card: its service, the calls it probably made unheard, and its likely next calls.
export function ServicePart({ id }: { id: string }) {
  const [s, setS] = useState<ShipServ | null>(null);
  useEffect(() => {
    let live = true;
    get<ShipServ>(`/live/ships/services/${encodeURIComponent(id)}`).then((x) => live && setS(x)).catch(() => {});
    return () => { live = false; };
  }, [id]);
  if (!s || !s.service) return s && s.calls_logged >= 3 ? <p className="small muted" style={{ margin: "4px 0" }}><b>Service: </b>not learned yet ({s.calls_logged} calls kept; a loop shows once it has been sailed twice).</p> : null;
  const sv = s.service;
  return (
    <div style={{ margin: "6px 0" }}>
      <p className="small" style={{ margin: "4px 0" }}><b>Service: </b><Link href={`/live?tab=services&service=${sv.id}`}>{serviceName(sv)}</Link>{" "}
        <GradePill g={sv.grade} /> <span className="muted">{sv.often ? `${sv.often}, ` : ""}{days(sv.round_days)} round trip; this ship seen round {s.rounds}×</span></p>
      <LoopStrip s={sv} />
      {s.next.calls.length > 0 && <>
        <p className="small" style={{ margin: "4px 0 0" }}><b>Likely calls</b> <span className="muted">(on from {s.next.from?.name}, where it was last seen in port, by the loop&apos;s usual times)</span></p>
        <table className="small"><tbody>{s.next.calls.map((c) => (
          <tr key={`${c.port}${c.arrive}`} style={{ opacity: c.passed ? 0.7 : 1 }}><td>{c.name}</td>
            <td style={EST}>{c.passed ? "probably called " : ""}about {day(c.arrive)} to {day(c.leave)}
              {c.passed ? <span className="muted"> (not heard)</span> : c.there_now ? <span className="muted"> (may be there now)</span> : null}</td>
            <td><Estimated chance={c.chance} /></td></tr>))}</tbody></table></>}
      {s.next.note && <p className="small muted" style={{ margin: "2px 0" }}>{s.next.note}</p>}
      {s.missed.length > 0 && <details className="small"><summary>Calls it probably made where we didn&apos;t hear it ({s.missed.length})</summary>
        <table className="small"><tbody>{[...s.missed].reverse().map((c) => (
          <tr key={`${c.port}${c.arrived}`}><td>{c.name}</td><td style={EST}>about {day(c.arrived)} to {day(c.left)}</td><td><Estimated chance={c.chance} /></td></tr>))}</tbody></table>
        <p className="caption">Seen at one port and next at a port two to four stops further round its loop, in about the time the loop takes: the stops between are filled in. On the map they show as a dotted line.</p>
      </details>}
    </div>
  );
}

// A port's history: the services that call here, the ships they will likely bring, and calls here we probably missed.
export function PortServices({ sv, openShip }: { sv: PortServ | null | undefined; openShip: (id: string) => void }) {
  if (!sv || !sv.services.length) return null;
  return (
    <div style={{ marginTop: 8 }}>
      <h3 className="small" style={{ margin: "8px 0 2px" }}>Services calling here</h3>
      <table className="small"><thead><tr><th>Service</th><th>Loop</th><th>How often</th><th className="num">Typical stay here</th><th>Grade</th></tr></thead>
        <tbody>{sv.services.map((s) => (
          <tr key={s.id} style={{ opacity: s.active ? 1 : 0.6 }}><td><Link href={`/live?tab=services&service=${s.id}`}>{serviceName(s)}</Link></td>
            <td>{s.port_names.join(" → ")}</td><td>{s.active ? s.often ?? "—" : "not seen lately"}</td><td className="num">{stay(s.stay_h)}</td><td><GradePill g={s.grade} /></td></tr>))}
        </tbody></table>
      {sv.coming.length > 0 && <details className="small" style={{ marginTop: 6 }}><summary>Likely to call in the next 3 weeks, by their loops ({sv.coming.length})</summary>
        <table className="small"><tbody>{sv.coming.map((c) => (
          <tr key={`${c.id}${c.arrive}`} onClick={() => openShip(String(c.id))} style={{ cursor: "pointer" }}><td>{c.ship ?? c.id}</td>
            <td style={EST}>about {day(c.arrive)}{c.there_now ? " (may be there now)" : ""}</td><td><Estimated chance={c.chance} /></td></tr>))}</tbody></table></details>}
      {sv.missed.length > 0 && <details className="small" style={{ marginTop: 6 }}><summary>Calls here we probably missed in the last 90 days ({sv.missed.length})</summary>
        <table className="small"><tbody>{sv.missed.map((c) => (
          <tr key={`${c.id}${c.arrived}`} onClick={() => openShip(String(c.id))} style={{ cursor: "pointer" }}><td>{c.ship ?? c.id}</td>
            <td style={EST}>about {day(c.arrived)}</td><td><Estimated chance={c.chance} /></td></tr>))}</tbody></table>
        <p className="caption">Not counted in the calls above: these are guesses from each ship&apos;s loop, where it was seen before and after but not here.</p></details>}
    </div>
  );
}
