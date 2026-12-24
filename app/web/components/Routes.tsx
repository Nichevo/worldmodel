"use client";

// Routes flown (OpenSky's daily list of every flight): the map's picker, a route's card, an airport's
// destinations, the busiest-routes table and a plane's recent flights.
import { useEffect, useState } from "react";
import CountryChoice from "@/components/CountryChoice";
import { get } from "@/lib/api";
import {
  airportRoutes, planeFlights, ROUTE_DOMESTIC, ROUTE_INTL, routePair, routeTable, routesStatus, SCOPE_WORDS, setRoutesOpts, useRoutesOpts,
  type AirportRoutes, type PlaneFlights, type RoutePair, type RouteScope, type RouteTable, type RoutesStatus,
} from "@/lib/routes";
import { timeText, dayText } from "@/lib/format";

const n1 = (v: number) => (v >= 10 ? Math.round(v).toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 1 }));
const change = (p: number | null | undefined) => (p == null ? "" : `${p > 0 ? "+" : ""}${p.toFixed(0)}%`);
const changeColour = (p: number | null | undefined) => (p == null ? undefined : p >= 5 ? "var(--good, #2a7)" : p <= -5 ? "var(--bad, #c33)" : undefined);

function statusText(s: RoutesStatus | null): string {
  if (!s) return "";
  const have = s.days ? `${s.days} day${s.days === 1 ? "" : "s"} saved (${dayText(s.first)} to ${dayText(s.last)})` : "No days saved yet";
  const busy = s.busy ? ", fetching a day now" : "";
  const left = s.credits_left != null ? `, ${s.credits_left.toLocaleString()} OpenSky flight credits left today` : "";
  const now = s.long_now ? ` Asking airports for ${dayText(s.long_now.day)}'s long flights: ${s.long_now.asked} of ${s.long_now.of} asks done.` : "";
  const long = s.long_of && (s.long_days ?? 0) < s.long_of
    ? ` Long flights (over two hours, most international ones) added for ${s.long_days ?? 0} of the last ${s.long_of} days${now ? "." : "; the rest are filled in day by day."}${now}` : "";
  return `${have}${busy}${left}.${long}${s.error ? ` ${s.error}` : ""}`;
}

// Domestic and international together, or one of them: a small row of buttons.
export function ScopeButtons({ value, onChange }: { value: RouteScope; onChange: (v: RouteScope) => void }) {
  return (
    <span className="chips-row small" role="group" aria-label="Which routes" style={{ display: "inline-flex", gap: 4, margin: "2px 0" }}>
      {(["all", "domestic", "international"] as RouteScope[]).map((k) => (
        <button key={k} type="button" className={`chip${k === "all" ? "" : " kind"}${value === k ? "" : " off"}`} aria-pressed={value === k} onClick={() => onChange(k)}
          style={k === "all" ? undefined : { borderColor: k === "domestic" ? ROUTE_DOMESTIC : ROUTE_INTL }}>
          {k !== "all" && <i style={{ background: k === "domestic" ? ROUTE_DOMESTIC : ROUTE_INTL }} />}
          {k === "all" ? "Both" : k === "domestic" ? "Domestic" : "International"}</button>))}
    </span>
  );
}

function useStatus(): RoutesStatus | null {
  const [s, setS] = useState<RoutesStatus | null>(null);
  useEffect(() => {
    const ask = () => routesStatus().then(setS).catch(() => setS(null));
    ask();
    const t = setInterval(ask, 60_000); // the long flights fill in over a few hours: keep the note current
    return () => clearInterval(t);
  }, []);
  return s;
}

// Small bars with the value at the end (share of the whole).
function Bars({ rows, onPick, colour = "var(--series-1)" }: { rows: { key: string; label: string; value: number; text: string }[]; onPick?: (key: string) => void; colour?: string }) {
  const top = Math.max(...rows.map((r) => r.value), 1e-9);
  return (
    <div className="small" style={{ display: "grid", gap: 2 }}>
      {rows.map((r) => (
        <div key={r.key} style={{ display: "grid", gridTemplateColumns: "minmax(80px, 40%) 1fr", gap: 6, alignItems: "center" }}>
          {onPick ? <button type="button" className="link small" style={{ textAlign: "left", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
            title={`Show ${r.label}'s routes`} onClick={() => onPick(r.key)}>{r.label}</button>
            : <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={r.label}>{r.label}</span>}
          <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
            <span style={{ height: 8, width: `${Math.max(2, (r.value / top) * 75)}%`, background: colour, borderRadius: 2 }} />
            <span>{r.text}</span></span>
        </div>))}
    </div>
  );
}

// Flights a day over time, as a thin line (inline SVG: it sits in small popups).
function Spark({ series, days }: { series: { day: string; flights: number }[]; days: number }) {
  if (series.length < 2) return null;
  const w = 260, h = 44, top = Math.max(...series.map((s) => s.flights), 1);
  const x = (i: number) => (i / (series.length - 1)) * w, y = (v: number) => h - 2 - (v / top) * (h - 4);
  const pts = series.map((s, i) => `${x(i).toFixed(1)},${y(s.flights).toFixed(1)}`).join(" ");
  const from = series.length - days;
  return (
    <svg width="100%" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img"
      aria-label={`Flights a day from ${series[0].day} to ${series[series.length - 1].day}`} style={{ display: "block", height: h }}>
      {from > 0 && <rect x={x(from)} y={0} width={w - x(from)} height={h} fill="var(--series-1)" opacity={0.08} />}
      <polyline points={pts} fill="none" stroke="var(--series-1)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

// One route both ways: flights a day, change, over time, airlines, plane types, hours.
export function RouteCard({ a, b }: { a: string; b: string }) {
  const { days } = useRoutesOpts();
  const [d, setD] = useState<RoutePair | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setD(null); setErr(null);
    routePair(a, b, days).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [a, b, days]);
  if (err) return <p className="small error">{err}</p>;
  if (!d) return <p className="small muted">Loading…</p>;
  const shown = d.series.filter((s) => s.flights > 0);
  const busiest = d.hours_utc.indexOf(Math.max(...d.hours_utc));
  return (
    <div className="small" style={{ maxWidth: 560 }}>
      <p style={{ margin: "2px 0" }}><b style={{ fontSize: "1.3em" }}>{n1(d.per_day)}</b> flights a day over the last {d.days} day{d.days === 1 ? "" : "s"}
        {d.change_pct != null && <> (<span style={{ color: changeColour(d.change_pct) }}>{change(d.change_pct)}</span> on the 4 weeks before)</>}</p>
      <p className="muted" style={{ margin: "2px 0" }}>{d.a_name} to {d.b_name}: {d.from_a.toLocaleString()} · {d.b_name} to {d.a_name}: {d.from_b.toLocaleString()}
        {d.hours_utc.some(Boolean) && <> · busiest hour {String(busiest).padStart(2, "0")}:00 UTC</>}</p>
      {shown.length > 1 && <><Spark series={d.series} days={d.days} />
        <p className="caption" style={{ margin: 0 }}>Flights each day, last {d.series.length} days (shaded: the period picked)</p></>}
      {d.airlines.length > 0 && <><b>Airlines</b> <span className="muted">(by flight number)</span>
        <Bars rows={d.airlines.map((x) => ({ key: x.code, label: x.code === "-" ? x.name : `${x.name} (${x.code})`, value: x.share, text: `${Math.round(x.share * 100)}%` }))} /></>}
      {d.types.length > 0 && d.types.some((t) => t.type !== "-") && <><b>Planes</b>
        <Bars rows={d.types.map((x) => ({ key: x.type, label: x.type === "-" ? "Type not known" : x.type, value: x.share, text: `${Math.round(x.share * 100)}%` }))} /></>}
    </div>
  );
}

// Where flights from one airport go: to each airport (click one for that route) and to each country,
// domestic and international together or apart.
export function AirportRoutesCard({ code, onRoute }: { code: string; onRoute?: (a: string, b: string, title: string) => void }) {
  const { days, scope: mapScope } = useRoutesOpts();
  const [scope, setScope] = useState<RouteScope>(mapScope);
  useEffect(() => setScope(mapScope), [mapScope]);
  const [d, setD] = useState<AirportRoutes | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  useEffect(() => {
    let live = true;
    setD(null); setErr(null);
    airportRoutes(code, days, scope).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [code, days, scope]);
  if (err) return <p className="small error">{err}</p>;
  if (!d) return <p className="small muted">Loading…</p>;
  const pick = onRoute ? (k: string) => onRoute(d.icao, k, `${d.name} – ${d.destinations.find((x) => x.icao === k)?.name ?? k}`) : undefined;
  const bars = (list: AirportRoutes["destinations"]) => list.map((x) => ({ key: x.icao, label: `${x.name}${x.iata ? ` (${x.iata})` : ""}`, value: x.per_day, text: n1(x.per_day) }));
  const colour = scope === "international" ? ROUTE_INTL : scope === "domestic" ? ROUTE_DOMESTIC : "var(--series-1)";
  const list = all ? d.destinations : d.destinations.slice(0, 10);
  const split = d.domestic_per_day != null && d.international_per_day != null;
  return (
    <div className="small">
      <p style={{ margin: "2px 0" }}>{n1(d.departures_per_day)} departures and {n1(d.arrivals_per_day)} arrivals a day
        {split && <>: <b style={{ color: ROUTE_DOMESTIC }}>{n1(d.domestic_per_day!)}</b> domestic and <b style={{ color: ROUTE_INTL }}>{n1(d.international_per_day!)}</b> international flights a day</>}
        {" "}(last {d.days} day{d.days === 1 ? "" : "s"}).</p>
      <ScopeButtons value={scope} onChange={(v) => { setScope(v); setAll(false); }} />
      {!d.destinations.length ? <p className="small muted">No {scope === "all" ? "" : `${scope} `}flights to or from {d.name} in the days saved.</p>
        : scope === "all" && (d.top_domestic?.length || d.top_international?.length) && !all ? (
          <>
            {!!d.top_international?.length && <><b>International, flights a day both ways</b> <span className="muted">({d.international_routes} routes)</span>
              <Bars colour={ROUTE_INTL} rows={bars(d.top_international)} onPick={pick} /></>}
            {!!d.top_domestic?.length && <><b>Domestic, flights a day both ways</b> <span className="muted">({d.domestic_routes} routes)</span>
              <Bars colour={ROUTE_DOMESTIC} rows={bars(d.top_domestic)} onPick={pick} /></>}
            {d.destinations.length > 10 && <button type="button" className="link small" onClick={() => setAll(true)}>All {d.destinations.length} together</button>}
          </>
        ) : (
          <>
            <b>Flights a day, both ways</b>
            <Bars colour={colour} rows={bars(list)} onPick={pick} />
            {d.destinations.length > 10 && <button type="button" className="link small" onClick={() => setAll(!all)}>{all ? "Fewer" : `All ${d.destinations.length}`}</button>}
          </>
        )}
      {(d.countries?.length ?? 0) > 1 && <><br /><b>By country</b>
        <Bars colour={colour} rows={d.countries.slice(0, 8).map((c) => ({ key: c.country, label: c.country, value: c.share, text: `${Math.round(c.share * 100)}%` }))} /></>}
      {d.long != null && d.long < d.days && <p className="caption" style={{ margin: "4px 0 0" }}>Long flights (over two hours, most international ones) are in {d.long} of these {d.days} days so far; the rest are being filled in.</p>}
    </div>
  );
}

// The map's picker for Routes flown: the period, one airport (typed or picked), and the smallest route shown.
export function RoutesBar() {
  const o = useRoutesOpts();
  const status = useStatus();
  const [choices, setChoices] = useState<{ icao: string; iata?: string | null; name: string; country?: string | null; per_day: number }[]>([]);
  const [text, setText] = useState(o.airport);
  useEffect(() => setText(o.airport), [o.airport]);
  useEffect(() => { get<typeof choices>(`/routes/airports?days=${o.days}`).then(setChoices).catch(() => setChoices([])); }, [o.days]);
  const pick = (v: string) => {
    const t = v.trim().toUpperCase();
    if (!t) { setRoutesOpts({ airport: "" }); return; }
    const hit = choices.find((c) => c.icao === t || (c.iata ?? "").toUpperCase() === t)
      ?? choices.find((c) => `${c.name} (${c.iata ?? c.icao})`.toUpperCase() === t);
    if (hit) setRoutesOpts({ airport: hit.icao });
    else if (/^[A-Z0-9]{3,4}$/.test(t)) setRoutesOpts({ airport: t });
  };
  return (
    <span className="routes-bar" style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }} onClick={(e) => e.stopPropagation()}>
      <b>Routes flown</b>
      <select value={o.days} onChange={(e) => setRoutesOpts({ days: +e.target.value })} aria-label="Over the last">
        <option value={1}>last day</option><option value={7}>last 7 days</option><option value={30}>last 30 days</option><option value={90}>last 90 days</option>
      </select>
      <input list="wm-route-airports" value={text} placeholder="Airport (AKL, NZAA)" aria-label="Airport" style={{ width: 130 }}
        onChange={(e) => { setText(e.target.value); if (choices.some((c) => `${c.name} (${c.iata ?? c.icao})` === e.target.value)) pick(e.target.value); }}
        onKeyDown={(e) => { if (e.key === "Enter") pick(text); }} onBlur={() => pick(text)} />
      <datalist id="wm-route-airports">{choices.map((c) => <option key={c.icao} value={`${c.name} (${c.iata ?? c.icao})`}>{c.country ?? ""} · {n1(c.per_day)} a day</option>)}</datalist>
      {o.airport && <button type="button" className="link small" onClick={() => setRoutesOpts({ airport: "" })}>All airports</button>}
      <select value={o.scope ?? "all"} onChange={(e) => setRoutesOpts({ scope: e.target.value as RouteScope })} aria-label="Which routes">
        {(Object.keys(SCOPE_WORDS) as RouteScope[]).map((k) => <option key={k} value={k}>{SCOPE_WORDS[k]}</option>)}
      </select>
      <select value={o.min} onChange={(e) => setRoutesOpts({ min: +e.target.value })} aria-label="Smallest route shown">
        <option value={0}>every route</option><option value={0.15}>1 flight a week or more</option><option value={0.5}>1 flight in 2 days or more</option><option value={2}>2 a day or more</option>
        <option value={5}>5 a day or more</option><option value={10}>10 a day or more</option>
      </select>
      {status && <span className="muted" title="OpenSky's list of every flight, asked once a day for the day before">{statusText(status)}</span>}
    </span>
  );
}

// Busiest routes (or country pairs), flights a day now against the 4 weeks before or a year ago.
export function RoutesTable() {
  const [country, setCountry] = useState("");
  const [by, setBy] = useState<"route" | "country">("route");
  const [compare, setCompare] = useState<"4w" | "1y">("4w");
  const [days, setDays] = useState(7);
  const [scope, setScope] = useState<RouteScope>("all");
  const [d, setD] = useState<RouteTable | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const status = useStatus();
  useEffect(() => {
    let live = true;
    setD(null); setErr(null);
    routeTable({ country, days, compare, by, scope }).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [country, days, compare, by, scope]);
  return (
    <div className="card">
      <h3>Busiest routes</h3>
      <div className="chips-row small" style={{ gap: 8, flexWrap: "wrap" }}>
        <select value={by} onChange={(e) => setBy(e.target.value as typeof by)} aria-label="Rows">
          <option value="route">Airport to airport</option><option value="country">Country to country</option></select>
        <select value={days} onChange={(e) => setDays(+e.target.value)} aria-label="Over the last">
          <option value={7}>last 7 days</option><option value={30}>last 30 days</option><option value={90}>last 90 days</option></select>
        <select value={compare} onChange={(e) => setCompare(e.target.value as typeof compare)} aria-label="Against">
          <option value="4w">against the 4 weeks before</option><option value="1y">against a year before</option></select>
        <ScopeButtons value={scope} onChange={setScope} />
        {country ? <><CountryChoice value={country} onChange={setCountry} /><button className="link small" onClick={() => setCountry("")}>All countries</button></>
          : <button className="link small" onClick={() => setCountry("NZL")}>Only one country…</button>}
      </div>
      {err ? <p className="error">{err}</p> : !d ? <p className="small muted">Loading…</p> : !d.rows.length ? (
        <p className="small muted">No routes saved yet. The app asks OpenSky once a day for the day before&apos;s list of every flight
          (needs the OpenSky key in Settings, and Settings &gt; Transport &gt; Routes flown ticked). {statusText(status ?? d.status ?? null)}</p>
      ) : (
        <>
          <div style={{ maxHeight: 520, overflowY: "auto" }}>
            <table className="small">
              <thead><tr><th>{by === "country" ? "Countries" : "Route"}</th><th className="num">Flights a day</th>
                <th className="num">Before</th><th className="num">Change</th>{by === "route" && <th>Top airline</th>}</tr></thead>
              <tbody>{d.rows.map((r) => {
                const k = `${r.a}|${r.b}`;
                return [
                  <tr key={k} style={by === "route" ? { cursor: "pointer" } : undefined} onClick={by === "route" ? () => setOpen(open === k ? null : k) : undefined}
                    title={by === "route" ? "Click for the route's airlines, planes and days" : undefined}>
                    <td><span title={r.intl ? "International" : r.intl === false ? "Domestic" : undefined}
                      style={{ display: "inline-block", width: 8, height: 8, borderRadius: 4, marginRight: 4, background: r.intl ? ROUTE_INTL : r.intl === false ? ROUTE_DOMESTIC : "transparent" }} />
                      {r.a_name} – {r.b_name} <span className="muted">{by === "route" ? `${r.a}–${r.b}` : ""}</span></td>
                    <td className="num">{n1(r.per_day)}</td><td className="num">{r.before != null ? n1(r.before) : ""}</td>
                    <td className="num" style={{ color: changeColour(r.change_pct) }}>{change(r.change_pct)}</td>
                    {by === "route" && <td>{r.top_airline ?? ""}</td>}
                  </tr>,
                  open === k ? <tr key={`${k}-open`}><td colSpan={5}><RouteCard a={r.a} b={r.b} /></td></tr> : null,
                ];
              })}</tbody>
            </table>
          </div>
          <p className="caption">Flights a day both ways, {d.from} to {dayText(d.to)} (UTC days), from OpenSky&apos;s list of every flight its receivers heard.
            {d.compare_days ? ` Compared with ${d.compare === "1y" ? "the same days a year before" : `the ${d.compare_days} days before`}.` : " Nothing older saved to compare with yet."}
            {" "}Blue dot: domestic (both airports in one country); purple: international.
            {d.long != null && d.long < d.days ? ` Long flights (over two hours, most international ones) are in ${d.long} of these ${d.days} days so far; the rest are being filled in.` : ""}
            {" "}Flights with no airport worked out at either end (gliders, short hops, places with few receivers) are left out.</p>
        </>
      )}
    </div>
  );
}

// One plane's flights in OpenSky's daily lists (airports it left and landed at).
export function PlaneRecentFlights({ icao }: { icao: string }) {
  const [d, setD] = useState<PlaneFlights | null>(null);
  useEffect(() => {
    let live = true;
    setD(null);
    planeFlights(icao, 14).then((x) => live && setD(x)).catch(() => live && setD({ icao24: icao, days: 0, flights: [], note: "Could not read the daily lists." }));
    return () => { live = false; };
  }, [icao]);
  const t = (s: number) => timeText(s * 1000, { year: false, weekday: true });
  return (
    <>
      <h3 className="small" style={{ margin: "8px 0 2px" }}>Recent flights <span className="muted" style={{ fontWeight: 400 }}>(OpenSky&apos;s daily list, last 14 days)</span></h3>
      {!d ? <p className="small muted">Reading…</p> : !d.flights.length ? <p className="small muted">{d.note ?? "None."}</p> : (
        <div style={{ maxHeight: 200, overflowY: "auto" }}>
          <table className="small">
            <thead><tr><th>Left</th><th>Callsign</th><th>From</th><th>To</th><th>Time</th></tr></thead>
            <tbody>{d.flights.map((f) => {
              const m = Math.round((f.last_seen - f.first_seen) / 60);
              return (
                <tr key={`${f.first_seen}${f.callsign}`}><td>{t(f.first_seen)}</td><td>{f.callsign ?? ""}</td>
                  <td title={f.from ?? undefined}>{f.from_name ?? <span className="muted">not known</span>}</td>
                  <td title={f.to ?? undefined}>{f.to_name ?? <span className="muted">not known</span>}</td>
                  <td>{Math.floor(m / 60)} h {m % 60} min</td></tr>);
            })}</tbody>
          </table>
        </div>)}
    </>
  );
}
