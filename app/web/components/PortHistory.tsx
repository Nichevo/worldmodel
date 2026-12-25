"use client";

import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import { LateWord, hrs, type Late } from "@/components/ShipSchedule";
import { PortServices, type PortServ } from "@/components/ShipServices";
import { openAsk } from "@/lib/ai";
import { get } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { dayText, timeText } from "@/lib/format";

// Ships and planes > Ports: one port's history from the cargo and container ships we followed
// there. Each call's arrival and departure against what was first booked (the port's own list
// where it has one, else the ship's own first ETA, which measures arrivals only), how long it
// stayed, and what that adds up to: late against on time week by week, time in port, by line
// and by the port the ships came from. Our own sample, not the port's official figures.

// Ships that arrived on gale or big-swell days, or during a strike, against calmer days (the port's
// weather from Port pressure's PortWatch port nearest it). Shown once there are calls on rough days.
function WeatherDays({ h }: { h: History }) {
  const w = h.weather;
  if (!w || !w.weather_days) return null;
  const g = Object.fromEntries(w.groups.map((x) => [x.kind, x]));
  if (!(g.gale?.calls || g.strike?.calls)) return null;
  return (
    <div style={{ marginTop: 8 }}>
      <h3 className="small" style={{ margin: "8px 0 2px" }}>On rough days and strike days</h3>
      <table className="small"><thead><tr><th>Arrived on</th><th className="num">Calls</th><th className="num">Arrived late</th><th className="num">Median time in port</th></tr></thead>
        <tbody>{w.groups.filter((x) => x.calls).map((x) => (
          <tr key={x.kind}><td>{x.name}</td><td className="num">{x.calls}</td><td className="num">{x.late_pct == null ? "—" : `${Math.round(x.late_pct)}%`}</td>
            <td className="num">{dur(x.stay_median_h)}</td></tr>))}</tbody></table>
      <p className="caption">The day each ship arrived (UTC) against the weather at {w.port.name} kept for Port pressure (Open-Meteo, {w.port.km} km away) and the strikes kept there.
        Late is more than a day after booked. Few calls on rough days make a shaky comparison.</p>
    </div>
  );
}

export type PortSeen = { id: string; name: string | null; country: string | null; locode: string | null; calls: number; ships: number; last: number; list: boolean };
type HCall = {
  ship: string | null; id: number | null; imo: number | null; line: string | null; came_from: string | null; went_to: string | null;
  port: string; by: "port" | "ship" | null; arr_booked: number | null; arr_now: number | null; arr_at: number | null; arr_late_h: number | null;
  dep_booked: number | null; dep_now: number | null; dep_at: number | null; dep_late_h: number | null;
  stay_h: number | null; stay_booked_h: number | null; in_port_h: number | null; changes: number;
  stage: "left" | "in_port" | "coming" | "missed" | "gone"; seen_by: "port" | "ais" | null;
  arr_state: Late | `expected_${Late}` | null; dep_state: Late | `expected_${Late}` | null;
};
type Group = { name: string; calls: number; measured: number; on_time: number; late: number; avg_late_h: number | null; stay_median_h: number | null };
type Summary = {
  calls: number; ships: number; in_port_now: number; missed: number; gone?: number;
  arrivals: number; arr_late: number; arr_early: number; arr_avg_h: number | null; arr_median_h: number | null; arr_by_port: number; arr_by_ship: number;
  departures: number; dep_late: number; dep_early: number; dep_avg_h: number | null; dep_median_h: number | null;
  stays: number; stay_avg_h: number | null; stay_median_h: number | null; stay_p90_h: number | null; stay_max_h: number | null;
  stay_booked_avg_h: number | null; in_port_avg_h: number | null; late_in: number; late_in_late_out: number;
};
type History = {
  port: { id: string; name: string | null; country: string | null; locode: string | null; list: boolean };
  days: number; since: number | null; summary: Summary; on: boolean;
  weeks: { week: number; calls: number; late: number; on_time: number; early: number; unmeasured: number; stay_median_h: number | null }[];
  by_day?: { day: number; calls: number; late: number; on_time: number; early: number; unmeasured: number; stay_median_h: number | null }[];
  lines: Group[]; came_from: Group[]; calls: HCall[]; coming: HCall[];
  weather?: { port: { id: string; name: string | null; km: number }; weather_days: number;
    groups: { kind: "strike" | "gale" | "calm"; name: string; calls: number; late_pct: number | null; stay_median_h: number | null }[] } | null;
  services?: PortServ | null;
};

const PERIODS: [number, string][] = [[30, "30 days"], [90, "90 days"], [365, "a year"], [3650, "all kept"]];
const short = (t?: number | null) => (t ? timeText(t * 1000, { year: false }) : "");
const dur = (h?: number | null) => (h == null ? "—" : Math.abs(h) >= 48 ? `${(h / 24).toFixed(1)} days` : `${Math.round(h)} h`);
const share = (n: number, of: number) => (of ? `${Math.round((n / of) * 100)}%` : "—");
const STAY_BINS: [number, string][] = [[6, "under 6 h"], [12, "6–12 h"], [24, "12–24 h"], [48, "1–2 days"], [72, "2–3 days"], [120, "3–5 days"], [Infinity, "over 5 days"]];
const COLOURS = { late: "#c92a2a", on_time: "#2b8a3e", early: "#1c7ed6", unmeasured: "#adb5bd" };

// One port: a box to type in (any part of the name, the country or the port code), a Browse button that lists every
// port seen country by country so a port can be found without knowing its name, and under it the ports opened last
// (this browser remembers them), or the ones with their own arrival list until any have been.
const OPENED = "worldmodel-ports-opened", KEEP = 8, BROWSE_ROWS = 60;
const KEY_COUNTRIES = ["New Zealand", "Australia", "United Kingdom", "United States"];
const opened = (): string[] => { try { return JSON.parse(localStorage.getItem(OPENED) ?? "[]") as string[]; } catch { return []; } };
const ago = (t: number) => { const d = Math.floor((Date.now() / 1000 - t) / 86400); return d <= 0 ? "today" : d === 1 ? "yesterday" : d < 60 ? `${d} days ago` : dayText(t * 1000); };
function PortPicker({ ports, value, onChange }: { ports: PortSeen[]; value: string; onChange: (id: string) => void }) {
  const label = (p: PortSeen) => `${p.name ?? p.id}${p.country ? `, ${p.country}` : ""}`;
  const named = (id: string) => { const p = ports.find((x) => x.id === id); return p ? label(p) : id; };
  const [text, setText] = useState(named(value));
  const [before, setBefore] = useState<string[]>([]);
  const [browse, setBrowse] = useState(false);
  const here = ports.find((p) => p.id === value)?.country ?? "";
  const [country, setCountry] = useState(here);
  const [filter, setFilter] = useState("");
  const [order, setOrder] = useState<"calls" | "name" | "last">("calls");
  const [listOnly, setListOnly] = useState(false);
  const [all, setAll] = useState(false);
  useEffect(() => { setBefore(opened()); }, []);
  useEffect(() => { setText(named(value)); }, [value]); // eslint-disable-line react-hooks/exhaustive-deps
  const open = (id: string) => {
    const next = [id, ...opened().filter((x) => x !== id)].slice(0, KEEP);
    try { localStorage.setItem(OPENED, JSON.stringify(next)); } catch { /* not kept */ }
    setBefore(next); setText(named(id)); onChange(id);
  };
  const type = (t: string) => {
    setText(t);
    const w = t.trim().toLowerCase(), p = ports.find((x) => label(x).toLowerCase() === w);
    if (p && p.id !== value) open(p.id);
  };
  // Countries with how many ports and calls each, the key countries first, then A to Z.
  const countries = useMemo(() => {
    const by = new Map<string, { ports: number; calls: number }>();
    for (const p of ports) { const c = p.country ?? ""; const x = by.get(c) ?? { ports: 0, calls: 0 }; x.ports++; x.calls += p.calls; by.set(c, x); }
    const rest = [...by.keys()].filter((c) => c && !KEY_COUNTRIES.includes(c)).sort((a, b) => a.localeCompare(b));
    return { by, key: KEY_COUNTRIES.filter((c) => by.has(c)), rest, none: by.has("") };
  }, [ports]);
  const shown = useMemo(() => {
    const w = filter.trim().toLowerCase();
    const rows = ports.filter((p) => (!country || (country === "-" ? !p.country : p.country === country)) && (!listOnly || p.list)
      && (!w || `${p.name ?? ""} ${p.country ?? ""} ${p.locode ?? ""} ${p.id}`.toLowerCase().includes(w)));
    const by = order === "name" ? (a: PortSeen, b: PortSeen) => (a.name ?? a.id).localeCompare(b.name ?? b.id)
      : order === "last" ? (a: PortSeen, b: PortSeen) => b.last - a.last : (a: PortSeen, b: PortSeen) => b.calls - a.calls;
    return rows.sort(by);
  }, [ports, country, filter, order, listOnly]);
  const kept = before.map((id) => ports.find((p) => p.id === id)).filter((p): p is PortSeen => !!p);
  const chips = kept.length ? kept : ports.filter((p) => p.list).slice(0, KEEP);
  const cn = (c: string) => { const x = countries.by.get(c); return x ? ` (${x.ports} port${x.ports === 1 ? "" : "s"})` : ""; };
  return (
    <div className="port-pick small">
      <div className="port-pick-top">
        <label>Port{" "}
          <input list="wm-ports-seen" value={text} placeholder={`Type part of a name, country or code (${ports.length.toLocaleString()} ports)`} style={{ width: 300 }}
            onChange={(e) => type(e.target.value)} onFocus={(e) => e.target.select()} onBlur={() => setText(named(value))} /></label>
        <button className={`chip${browse ? " on" : ""}`} aria-expanded={browse} onClick={() => { if (!browse) setCountry(here); setBrowse(!browse); }}>
          {browse ? "Hide the list" : "Browse ports by country"}</button>
      </div>
      <datalist id="wm-ports-seen">{ports.map((p) => <option key={p.id} value={label(p)}>{`${p.locode ? `${p.locode} · ` : ""}${p.calls} calls${p.list ? ", with its own arrival list" : ""}`}</option>)}</datalist>
      {browse && (
        <div className="port-browse">
          <div className="port-browse-bar">
            <label>Country{" "}
              <select value={country} onChange={(e) => { setCountry(e.target.value); setAll(false); }}>
                <option value="">All countries ({ports.length.toLocaleString()} ports)</option>
                {countries.key.length > 0 && <optgroup label="Key countries">{countries.key.map((c) => <option key={c} value={c}>{c}{cn(c)}</option>)}</optgroup>}
                <optgroup label="A to Z">{countries.rest.map((c) => <option key={c} value={c}>{c}{cn(c)}</option>)}</optgroup>
                {countries.none && <option value="-">Country not known{cn("")}</option>}
              </select></label>
            <input type="search" value={filter} placeholder="Filter these ports" onChange={(e) => { setFilter(e.target.value); setAll(false); }} style={{ width: 160 }} />
            <label>Order{" "}
              <select value={order} onChange={(e) => setOrder(e.target.value as typeof order)}>
                <option value="calls">Most calls</option><option value="name">A to Z</option><option value="last">Seen most lately</option>
              </select></label>
            <label><input type="checkbox" checked={listOnly} onChange={(e) => setListOnly(e.target.checked)} /> Only ports with their own arrival list</label>
          </div>
          {shown.length ? (
            <table className="small port-browse-list"><thead><tr><th>Port</th>{!country && <th>Country</th>}<th>Code</th><th className="num">Calls</th><th className="num">Ships</th><th>Last call</th></tr></thead>
              <tbody>{(all ? shown : shown.slice(0, BROWSE_ROWS)).map((p) => (
                <tr key={p.id} className={p.id === value ? "on" : undefined}>
                  <td><button className="link" onClick={() => { open(p.id); setBrowse(false); }}>{p.name ?? p.id}</button>{p.list && <span className="muted" title="Has its own arrival list, so arrivals and departures are measured against the port's bookings"> · own list</span>}</td>
                  {!country && <td>{p.country ?? "—"}</td>}<td className="muted">{p.locode ?? ""}</td>
                  <td className="num">{p.calls.toLocaleString()}</td><td className="num">{p.ships.toLocaleString()}</td><td>{p.last ? ago(p.last) : "—"}</td>
                </tr>))}</tbody></table>
          ) : <p className="muted">No ports match.</p>}
          {!all && shown.length > BROWSE_ROWS && <button className="link" onClick={() => setAll(true)}>Show all {shown.length.toLocaleString()} ports</button>}
        </div>
      )}
      {chips.length > 0 && <div className="chips-row"><span className="muted">{kept.length ? "Opened last" : "With their own arrival list"}</span>
        {chips.map((p) => <button key={p.id} className={`chip${p.id === value ? " on" : ""}`} aria-pressed={p.id === value} onClick={() => open(p.id)}>{p.name ?? p.id}</button>)}</div>}
    </div>
  );
}

// Calls a day for 30 and 90 days, a week beyond that. Every day (or week) in the span gets a slot,
// so a day with no calls shows as an empty slot, and bars sit on their own date rather than on a
// time axis where a week's bar is a thin stick at its Monday.
function WeeksChart({ h }: { h: History }) {
  const daily = h.days <= 90 && !!h.by_day?.length;
  const option = useMemo(() => () => {
    const w = daily ? h.by_day!.map((x) => ({ ...x, at: x.day })) : fillWeeks(h.weeks);
    const fmt = (t: number) => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
    const bar = (key: keyof typeof COLOURS, name: string) => ({
      type: "bar" as const, name, stack: "calls", data: w.map((x) => x[key]), barMaxWidth: 26, itemStyle: { color: COLOURS[key] },
    });
    return {
      tooltip: { trigger: "axis" as const },
      legend: { top: 0, textStyle: { color: cssVar("--ink-2") } },
      grid: { left: 44, right: 52, top: 48, bottom: w.length > 45 ? 60 : 28 },
      xAxis: { type: "category" as const, data: w.map((x) => (daily ? fmt(x.at) : `w/c ${fmt(x.at)}`)), axisLabel: { color: cssVar("--ink-2") } },
      yAxis: [
        { type: "value" as const, name: daily ? "calls a day" : "calls a week", minInterval: 1, axisLabel: { color: cssVar("--ink-2") }, splitLine: { lineStyle: { color: cssVar("--border") } } },
        { type: "value" as const, name: "hours in port", axisLabel: { color: cssVar("--ink-2") }, splitLine: { show: false } },
      ],
      ...(w.length > 45 ? { dataZoom: [{ type: "slider" as const, bottom: 8, height: 18 }, { type: "inside" as const, zoomOnMouseWheel: "shift" as const }] } : {}),
      series: [
        bar("late", "Arrived late"), bar("on_time", "On time"), bar("early", "Early"), bar("unmeasured", "No booking or ETA"),
        { type: "line" as const, name: "Median time in port", yAxisIndex: 1, data: w.map((x) => x.stay_median_h), connectNulls: true,
          symbolSize: 5, lineStyle: { width: 2, color: cssVar("--ink") }, itemStyle: { color: cssVar("--ink") } },
      ],
    };
  }, [h, daily]);
  if (!h.weeks.length) return null;
  return <EChart option={option} height={260} label={`Calls at ${h.port.name} each ${daily ? "day" : "week"}, late or on time, and the median time in port`} />;
}

// Weeks with no calls between the first and the last kept get an empty slot.
function fillWeeks(weeks: History["weeks"]) {
  if (!weeks.length) return [];
  const by = new Map(weeks.map((x) => [x.week, x]));
  const out = [];
  for (let t = weeks[0].week; t <= weeks[weeks.length - 1].week; t += 7 * 86400) {
    out.push({ ...(by.get(t) ?? { week: t, calls: 0, late: 0, on_time: 0, early: 0, unmeasured: 0, stay_median_h: null }), at: t });
  }
  return out;
}

function StayChart({ calls }: { calls: HCall[] }) {
  const counts = useMemo(() => {
    const c = STAY_BINS.map(() => 0);
    for (const r of calls) if (r.stay_h != null && r.stay_h >= 0) c[STAY_BINS.findIndex(([top]) => r.stay_h! < top)] += 1;
    return c;
  }, [calls]);
  const option = useMemo(() => () => ({
    tooltip: { trigger: "axis" as const },
    grid: { left: 40, right: 12, top: 16, bottom: 28 },
    xAxis: { type: "category" as const, data: STAY_BINS.map(([, l]) => l), axisLabel: { color: cssVar("--ink-2"), fontSize: 11 } },
    yAxis: { type: "value" as const, minInterval: 1, axisLabel: { color: cssVar("--ink-2") }, splitLine: { lineStyle: { color: cssVar("--border") } } },
    series: [{ type: "bar" as const, name: "Calls", data: counts, itemStyle: { color: cssVar("--series-1") }, label: { show: true, position: "top" as const, color: cssVar("--ink-2") } }],
  }), [counts]);
  if (!counts.some(Boolean)) return null;
  return <EChart option={option} height={190} label="How long ships stayed in port" />;
}

function GroupTable({ title, rows, note }: { title: string; rows: Group[]; note: string }) {
  if (!rows.length) return null;
  return (
    <div style={{ minWidth: 280, flex: 1 }}>
      <h3 className="small" style={{ margin: "8px 0 2px" }}>{title}</h3>
      <table className="small">
        <thead><tr><th>{note}</th><th>Calls</th><th title="Calls whose arrival could be measured against a booking or ETA">Measured</th><th>On time</th><th>Late</th><th>Average late</th><th>Median stay</th></tr></thead>
        <tbody>{rows.map((g) => (
          <tr key={g.name}><td>{g.name}</td><td>{g.calls}</td><td>{g.measured}</td><td>{g.measured ? share(g.on_time, g.measured) : "—"}</td>
            <td>{g.late || ""}</td><td>{g.avg_late_h == null ? "—" : Math.abs(g.avg_late_h) < 1 ? "0 h" : hrs(g.avg_late_h)}</td><td>{dur(g.stay_median_h)}</td></tr>))}
        </tbody>
      </table>
    </div>
  );
}

type Show = "all" | "late_in" | "late_out" | "long" | "in_port";
const SHOW: [Show, string][] = [["all", "All"], ["late_in", "Arrived late"], ["late_out", "Left late"], ["long", "Stayed over 2 days"], ["in_port", "In port now"]];

export default function PortHistory({ openShip, initial = "" }: { openShip: (id: string) => void; initial?: string }) {
  const [ports, setPorts] = useState<PortSeen[] | null>(null);
  const [pid, setPid] = useState(initial);
  const [days, setDays] = useState(90);
  const [h, setH] = useState<History | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [show, setShow] = useState<Show>("all");
  const [sort, setSort] = useState<"when" | "stay" | "late">("when");
  useEffect(() => {
    get<{ ports: PortSeen[] }>("/live/ports?days=3650").then((x) => {
      setPorts(x.ports);
      if (!initial && x.ports.length) setPid((x.ports.find((p) => p.list) ?? x.ports[0]).id);
    }).catch((e) => setErr(String(e.message ?? e)));
  }, [initial]);
  useEffect(() => { if (initial) setPid(initial); }, [initial]);
  useEffect(() => {
    if (!pid) return;
    let live = true;
    setErr(null);
    get<History>(`/live/ports/${encodeURIComponent(pid)}?days=${days}`).then((x) => live && setH(x))
      .catch((e) => { if (live) { setH(null); setErr(String(e.message ?? e)); } });
    return () => { live = false; };
  }, [pid, days]);
  const pick = (id: string) => {
    setPid(id);
    try { const u = new URL(window.location.href); if (u.pathname === "/live") { u.searchParams.set("port", id); window.history.replaceState(null, "", u.toString()); } } catch { /* not kept */ }
  };
  const rows = useMemo(() => {
    const all = h?.calls ?? [];
    const f = all.filter((r) => show === "all" || (show === "late_in" && r.arr_state === "late") || (show === "late_out" && r.dep_state === "late")
      || (show === "long" && (r.stay_h ?? 0) > 48) || (show === "in_port" && r.stage === "in_port"));
    const k = (r: HCall) => (sort === "stay" ? -(r.stay_h ?? -1) : sort === "late" ? -(r.arr_late_h ?? -1e9) : -(r.arr_at ?? r.arr_now ?? 0));
    return [...f].sort((a, b) => k(a) - k(b));
  }, [h, show, sort]);

  const sm = h?.summary;
  const name = h?.port.name ?? pid;
  const text = () => !h || !sm ? "" : [
    `${name} (${h.port.locode ?? h.port.id}), last ${h.days} days: ${sm.calls} calls by ${sm.ships} cargo ships we followed.`,
    `Arrivals measured: ${sm.arrivals}; late ${sm.arr_late}, early ${sm.arr_early}, average ${hrs(sm.arr_avg_h)} against first booking.`,
    `Departures measured: ${sm.departures}; late ${sm.dep_late}, average ${hrs(sm.dep_avg_h)}.`,
    `Time in port: median ${dur(sm.stay_median_h)}, average ${dur(sm.stay_avg_h)}, 9 in 10 under ${dur(sm.stay_p90_h)} (${sm.stays} stays).`,
    `By line: ${h.lines.map((g) => `${g.name} ${g.calls} calls, ${g.measured ? share(g.on_time, g.measured) : "n/a"} on time`).join("; ")}.`,
    `Came from: ${h.came_from.map((g) => `${g.name} ${g.calls}`).join("; ")}.`,
  ].join("\n");

  return (
    <section className="card">
      <div className="row" style={{ alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <h2 style={{ margin: 0 }}>{h ? name : "Pick a port"}</h2>
        <span className="spacer" />
        {h && <CardAsk onAsk={() => openAsk({ title: `Port history: ${name}`, parts: [{ key: "data", kind: "data", label: "Calls, lateness and time in port", text: text() }] })} />}
      </div>
      <p className="caption">For each port: the cargo and container ships we followed there, whether each arrived and left on time, and how long it stayed.
        On time means within a day of the first booking, as the shipping industry counts it. Ports with their own arrival list (Auckland, Tauranga, Port Chalmers, the NSW ports, Melbourne, Hong Kong, Singapore)
        give booked arrival and departure times; elsewhere an arrival is measured against the ship&apos;s own first ETA, and departures can&apos;t be.</p>
      <div className="table-tools small" style={{ flexWrap: "wrap" }}>
        {ports && <PortPicker ports={ports} value={pid} onChange={pick} />}
        <span className="seg" role="group" aria-label="How far back">
          {PERIODS.map(([d, l]) => <button key={d} className={d === days ? "on" : ""} aria-pressed={d === days} onClick={() => setDays(d)}>{l}</button>)}
        </span>
        {h?.since && <span className="muted">calls kept from {dayText(h.since * 1000)}</span>}
      </div>
      {ports && !ports.length && <p className="small muted">No port calls kept yet. They are kept while ships are collected and schedules are on (Settings › Transport);
        Open Waters fills in earlier calls for ships it has history for.</p>}
      {err && <p className="error">{err}</p>}
      {h && sm && (
        <>
          <div className="tiles" style={{ margin: "8px 0" }}>
            <div className="tile"><div className="label">Calls</div><div className="value">{sm.calls}</div>
              <div className="meta">by {sm.ships} ships{sm.in_port_now ? `, ${sm.in_port_now} in port now` : ""}{h.coming.length ? `, ${h.coming.length} booked in the next 2 weeks` : ""}</div></div>
            <div className="tile"><div className="label">Arrived on time</div>
              <div className="value">{sm.arrivals ? share(sm.arrivals - sm.arr_late - sm.arr_early, sm.arrivals) : "—"}</div>
              <div className="meta">{sm.arrivals ? <>late {sm.arr_late}, early {sm.arr_early} of {sm.arrivals} measured; typical {hrs(sm.arr_median_h)}</> : "no bookings or ETAs to measure against"}</div></div>
            <div className="tile"><div className="label">Left on time</div>
              <div className="value">{sm.departures ? share(sm.departures - sm.dep_late - sm.dep_early, sm.departures) : "—"}</div>
              <div className="meta">{sm.departures ? <>late {sm.dep_late}, early {sm.dep_early} of {sm.departures}; typical {hrs(sm.dep_median_h)}</> : h.port.list ? "no departures seen yet" : "this port has no list of booked departures"}</div></div>
            <div className="tile"><div className="label">Time in port</div><div className="value">{dur(sm.stay_median_h)}</div>
              <div className="meta">median of {sm.stays}; average {dur(sm.stay_avg_h)}, 9 in 10 under {dur(sm.stay_p90_h)}{sm.stay_booked_avg_h != null ? `; booked ${dur(sm.stay_booked_avg_h)} on average` : ""}</div></div>
            {sm.late_in > 0 && <div className="tile"><div className="label">Late in, late out</div><div className="value">{share(sm.late_in_late_out, sm.late_in)}</div>
              <div className="meta">of {sm.late_in} late arrivals also left late{sm.in_port_avg_h != null && Math.abs(sm.in_port_avg_h) >= 1
                ? `; in port ships ${sm.in_port_avg_h < 0 ? "make up" : "lose"} ${dur(Math.abs(sm.in_port_avg_h))} on average` : ""}</div></div>}
          </div>
          {!sm.calls && <p className="small muted">No calls at {name} in this period{h.coming.length ? "; the ships booked next are below" : ""}. Try a longer period.</p>}
          <WeeksChart h={h} />
          <div className="row" style={{ gap: 24, alignItems: "flex-start", flexWrap: "wrap" }}>
            <div style={{ minWidth: 300, flex: 1 }}>
              <h3 className="small" style={{ margin: "8px 0 2px" }}>How long ships stayed</h3>
              <StayChart calls={h.calls} />
            </div>
            <GroupTable title="By line" note="Line" rows={h.lines} />
          </div>
          <GroupTable title="By the port they came from" note="Came from" rows={h.came_from} />
          <PortServices sv={h.services} openShip={openShip} />
          <WeatherDays h={h} />
          {h.coming.length > 0 && (
            <details className="small" style={{ marginTop: 8 }}><summary>Booked in the next 2 weeks ({h.coming.length})</summary>
              <table className="small"><thead><tr><th>Ship</th><th>Due</th><th>Booking so far</th><th>Leaves</th><th>From</th></tr></thead>
                <tbody>{h.coming.map((r) => (
                  <tr key={`${r.ship}${r.arr_booked}`} onClick={() => r.id && openShip(String(r.id))} style={{ cursor: r.id ? "pointer" : undefined }}>
                    <td>{r.ship}{r.line ? <span className="muted"> · {r.line}</span> : null}</td><td>{short(r.arr_now)}</td>
                    <td><LateWord state={r.arr_state} h={r.arr_late_h} />{r.changes ? <span className="muted"> ({r.changes} changes)</span> : null}</td>
                    <td>{short(r.dep_now)}</td><td>{r.came_from ?? ""}</td></tr>))}
                </tbody></table>
            </details>
          )}
          {h.calls.length > 0 && (
            <>
              <h3 className="small" style={{ margin: "10px 0 2px" }}>Each call</h3>
              <div className="table-tools small" style={{ flexWrap: "wrap" }}>
                <span className="seg" role="group" aria-label="Which calls">
                  {SHOW.map(([k, l]) => <button key={k} className={k === show ? "on" : ""} aria-pressed={k === show} onClick={() => setShow(k)}>{l}</button>)}
                </span>
                <label>Sort by <select value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
                  <option value="when">newest first</option><option value="stay">longest stay</option><option value="late">latest arrival</option>
                </select></label>
                <span className="muted">{rows.length} of {h.calls.length}{h.summary.calls > h.calls.length ? ` (newest ${h.calls.length} of ${h.summary.calls} shown)` : ""}</span>
              </div>
              <div style={{ overflowX: "auto", maxHeight: 520, overflowY: "auto" }}>
                <table className="small">
                  <thead><tr><th>Ship</th><th>Arrived (vs booked)</th><th>Left (vs booked)</th><th>In port</th><th>Came from</th></tr></thead>
                  <tbody>{rows.map((r) => (
                    <tr key={`${r.id ?? r.ship}${r.arr_at ?? r.arr_now}`} onClick={() => r.id && openShip(String(r.id))} style={{ cursor: r.id ? "pointer" : undefined }}>
                      <td>{r.ship}{r.line ? <span className="muted"> · {r.line}</span> : null}{r.stage === "missed" ? <span className="muted" title="Booked but never seen there"> (not seen)</span> : null}{r.stage === "gone" ? <span className="muted" title="The port's lists stopped showing it and no departure was seen"> (left, time not seen)</span> : null}</td>
                      <td><span style={{ whiteSpace: "nowrap" }}>{short(r.arr_at ?? r.arr_now)}</span><br />
                        {r.by === null ? <span className="muted" title="No booking or ETA for this call">no booking</span> : <LateWord state={r.arr_state} h={r.arr_late_h} />}
                        {r.by === "ship" ? <span className="muted" title="Against the ship's own first ETA"> (ETA)</span> : null}</td>
                      <td><span style={{ whiteSpace: "nowrap" }}>{r.dep_at ? short(r.dep_at) : r.stage === "in_port" ? <span className="muted">still there</span> : ""}</span><br />
                        {r.dep_booked ? <LateWord state={r.dep_state} h={r.dep_late_h} /> : r.dep_at ? <span className="muted">no booked time</span> : null}</td>
                      <td title={r.stay_booked_h != null ? `${dur(r.stay_booked_h)} booked` : undefined}>{dur(r.stay_h)}
                        {r.in_port_h != null && Math.abs(r.in_port_h) >= 1 ? <><br /><span className="muted">{r.in_port_h < 0 ? `made up ${dur(-r.in_port_h)}` : `lost ${dur(r.in_port_h)}`}</span></> : null}</td>
                      <td>{r.came_from ?? ""}</td>
                    </tr>))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          <p className="caption">Actual times are the port&apos;s own where it gives them, else when we saw the ship stop within 15 km of the port and move off again, so a wait at anchor nearby counts as in port.
            Only cargo and container ships are followed, and only while ships are collected; Open Waters fills in earlier calls for the ships it has tracks for.
            Calls are kept as long as Settings › Transport › Keep schedules for. Click a ship for its own calls and route.</p>
        </>
      )}
      {!h && !err && pid && <p className="small muted">Loading…</p>}
    </section>
  );
}
