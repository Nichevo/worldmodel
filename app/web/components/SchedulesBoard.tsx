"use client";

import { Fragment, useEffect, useMemo, useState } from "react";
import Fold from "@/components/Fold";
import { hrs, OnTimePill, type OnTime } from "@/components/ShipSchedule";
import { get } from "@/lib/api";
import { clock, dayText } from "@/lib/format";
import { useRows } from "@/lib/rows";

// Ships and planes > Schedules: the ports' own arrival lists as one board, soonest first under each day, 50 ships at a
// time. Pick a port, or look for a ship, a line, a cargo or a place. Above it, in a line each, how often ships are on
// time by port and by shipping line. A ship heard on AIS opens its card (its ETA over time and its route).
type Row = { name: string; imo: number | null; id: number | null; port: string; booked: number; first_booked: number; moved_h: number; changes: number;
  own_eta: number | null; estimate: number | null; arrived_at: number | null; in_port: boolean; state: OnTime; late_h: number | null; measured_by: string;
  prev: string | null; next: string | null; cargo: string | null; voyage: string | null; line: string | null };
type Board = { rows: Row[]; ports: { name: string; country: string }[]; notes: Record<string, string>; on: boolean; lists_on: boolean };
type Share = { name: string; calls: number; on_time: number; share: number; avg_late_h: number };
type Shares = { days: number; lines: Share[]; ports: Share[] };

type Show = "all" | "late" | "on_time" | "not_tracked";
const SHOW: [Show, string, OnTime[]][] = [["all", "All", []], ["late", "Late or slipping", ["late", "slipping"]], ["on_time", "On time or early", ["on_time", "early"]], ["not_tracked", "As booked", ["not_tracked", "none"]]];
const SPANS: [number, string][] = [[2, "2 days"], [7, "A week"], [30, "A month"]];
const FEW = 10; // too few calls to put a share on the line above the list

const day = (t: number) => dayText(new Date(t * 1000), { year: false, weekday: true });
const at = (t: number) => clock(new Date(t * 1000));
// The other times beside a row: the hour alone on the row's own day, else with its day.
const beside = (t: number | null, booked: number) => (t ? (day(t) === day(booked) ? at(t) : `${dayText(new Date(t * 1000), { year: false })}, ${at(t)}`) : "");
const pct = (x: Share) => `${Math.round(x.share * 100)}%`;

export default function SchedulesBoard({ openShip }: { openShip: (id: string) => void }) {
  const [port, setPort] = useState("");
  const [days, setDays] = useState(7);
  const [show, setShow] = useState<Show>("all");
  const [q, setQ] = useState("");
  const [d, setD] = useState<Board | null>(null);
  const [shares, setShares] = useState<Shares | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    get<Board>(`/live/schedules?days=${days}`).then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => live && setErr(String(e.message ?? e)));
    return () => { live = false; };
  }, [days]);
  useEffect(() => { get<Shares>("/live/schedules/reliability?days=30").then(setShares).catch(() => {}); }, []);

  const needle = q.trim().toLowerCase();
  const here = useMemo(() => (d?.rows ?? []).filter((r) => (!port || r.port === port)
    && (!needle || [r.name, r.line, r.cargo, r.prev, r.next, r.port, r.voyage].some((x) => x?.toLowerCase().includes(needle)))), [d, port, needle]);
  const wanted = SHOW.find(([k]) => k === show)![2];
  const list = useMemo(() => (wanted.length ? here.filter((r) => wanted.includes(r.state)) : here), [here, wanted]);
  const { rows, more } = useRows(list, { what: "ships", again: `${port}|${days}|${show}|${needle}` });

  if (err) return <p className="error">{err}</p>;
  const n = (p: string) => (d?.rows ?? []).filter((r) => r.port === p).length;
  const off = d && (!d.on || !d.lists_on);
  return (
    <section className="card">
      <OnTimeLines shares={shares} notes={d?.notes ?? {}} />
      <div className="chips-row small" role="group" aria-label="Port" style={{ marginTop: 12 }}>
        <button className={`chip${!port ? " on" : ""}`} aria-pressed={!port} onClick={() => setPort("")}>Every port{d ? ` ${d.rows.length.toLocaleString("en")}` : ""}</button>
        {(d?.ports ?? []).map((p) => (
          <button key={p.name} className={`chip${port === p.name ? " on" : ""}`} aria-pressed={port === p.name} title={p.country} onClick={() => setPort(port === p.name ? "" : p.name)}>
            {p.name} {n(p.name).toLocaleString("en")}</button>))}
      </div>
      <div className="chips-row small">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ship, line, cargo or place" aria-label="Find a ship, a line, a cargo or a place" style={{ width: 210 }} />
        <span className="seg" role="group" aria-label="On time">
          {SHOW.map(([k, label, states]) => <button key={k} className={show === k ? "on" : ""} aria-pressed={show === k} onClick={() => setShow(k)}>
            {label}{d ? ` ${(states.length ? here.filter((r) => states.includes(r.state)).length : here.length).toLocaleString("en")}` : ""}</button>)}
        </span>
        <span className="seg" role="group" aria-label="Due within">
          {SPANS.map(([k, label]) => <button key={k} className={days === k ? "on" : ""} aria-pressed={days === k} onClick={() => setDays(k)}>{label}</button>)}
        </span>
      </div>
      {off && <p className="small muted">The port lists are only read while ships are collected and schedules are on (Settings › Transport).</p>}
      {!d ? <p className="muted">Loading…</p> : !list.length ? (
        <p className="small muted">{d.rows.length ? "No ships here." : "No bookings kept yet: the lists are read an hour or so after the app starts."}</p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table className="small board">
            <thead><tr><th>Due</th><th>Ship</th>{!port && <th>Port</th>}<th>On time?</th><th title="The arrival time the ship itself sends">Ship says</th>
              <th title="Our estimate from where the ship is and how fast it is going">We estimate</th><th>From</th><th>Going on to</th><th>Cargo</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <Fragment key={`${r.port}|${r.imo ?? r.name}|${r.first_booked}`}>
                  {(i === 0 || day(r.booked) !== day(rows[i - 1].booked)) && <tr className="day"><th colSpan={9} scope="rowgroup">{day(r.booked)}</th></tr>}
                  <BoardLine r={r} port={!port} openShip={openShip} />
                </Fragment>))}
            </tbody>
          </table>
        </div>)}
      {more}
    </section>
  );
}

function BoardLine({ r, port, openShip }: { r: Row; port: boolean; openShip: (id: string) => void }) {
  const moved = Math.abs(r.moved_h) >= 1;
  const first = new Date(r.first_booked * 1000);
  return (
    <tr>
      <td className="nowrap" title={moved ? `First booked for ${dayText(first, { year: false })}, ${clock(first)}; moved ${hrs(r.moved_h)}${r.changes > 1 ? ` in ${r.changes} changes` : ""}` : undefined}>
        {at(r.booked)}{r.arrived_at || r.in_port ? <span className="muted"> in port</span> : null}</td>
      <td>{r.id ? <button className="link" onClick={() => openShip(String(r.id))} title="Its ETA over time, its route and where it is now">{r.name}</button> : r.name}
        {r.line && !r.name.toUpperCase().startsWith(r.line.toUpperCase()) ? <span className="muted"> · {r.line}</span> : null}</td>
      {port && <td className="nowrap">{r.port}</td>}
      <td><OnTimePill state={r.state} late={r.late_h && Math.abs(r.late_h) >= 1 ? r.late_h : null} by={r.measured_by} /></td>
      <td className="nowrap">{beside(r.own_eta, r.booked)}</td>
      <td className="nowrap">{beside(r.estimate, r.booked)}</td>
      <td>{r.prev ?? ""}</td><td>{r.next ?? ""}</td><td>{r.cargo ?? ""}</td>
    </tr>
  );
}

// On time by port and by line over the last month, one line each, opened for the table; then where the bookings come from.
function OnTimeLines({ shares, notes }: { shares: Shares | null; notes: Record<string, string> }) {
  const lines = (shares?.lines ?? []).filter((x) => x.name !== "Other or not told");
  const some = (l: Share[]) => l.filter((x) => x.calls >= FEW);
  const last = Object.values(notes).map((x) => /at (\d\d):(\d\d)/.exec(x)).filter((m) => m !== null).map((m) => +m[1] * 60 + +m[2]).sort((a, b) => a - b).at(-1);
  const read = last === undefined ? "" : clock(new Date(new Date().setHours(0, last, 0, 0)));
  return (
    <div className="fold-list">
      {shares && shares.ports.length > 0 && (
        <Fold head={<><b className="nowrap">On time by port</b><span className="grow one-line ink-2">{some(shares.ports).map((x) => `${x.name} ${pct(x)}`).join(" · ") || "Too few calls yet"}</span></>}>
          <ShareTable what="Port" list={shares.ports} days={shares.days} />
        </Fold>)}
      {lines.length > 0 && (
        <Fold head={<><b className="nowrap">On time by shipping line</b><span className="grow one-line ink-2">{some(lines).map((x) => `${x.name} ${pct(x)}`).join(" · ") || "Too few calls yet"}</span></>}>
          <ShareTable what="Line" list={lines} days={shares!.days} />
        </Fold>)}
      <Fold head={<><b className="nowrap">Where the bookings come from</b><span className="grow one-line ink-2">{Object.keys(notes).length} ports&apos; own arrival lists, read every hour{read ? `, last at ${read}` : ""}</span></>}>
        <p className="small">Cargo and container ships booked into each port, from its own arrival list, with every change kept. Beside each booking: the arrival time the ship itself sends, and our estimate from
          where it is and how fast it is going. On time means within a day of the first booking, as the shipping industry counts it. Times are in your own time zone. Ships with a link have been heard on AIS.
          Singapore&apos;s list says only which side a ship came in from, or which port next door.</p>
        <ul className="small">{Object.values(notes).map((x) => <li key={x}>{x}</li>)}</ul>
      </Fold>
    </div>
  );
}

function ShareTable({ what, list, days }: { what: string; list: Share[]; days: number }) {
  return (
    <>
      <table className="small tight"><thead><tr><th>{what}</th><th className="num">On time</th><th className="num">Calls</th><th className="num">Average late</th></tr></thead>
        <tbody>{list.map((x) => <tr key={x.name}><td>{x.name}</td><td className="num">{pct(x)}</td><td className="num">{x.calls.toLocaleString("en")}</td><td className="num">{Math.round(x.avg_late_h)} h</td></tr>)}</tbody></table>
      <p className="caption">The share of calls we saw arrive within a day of their first booking, over {days} days. Our own sample from these ports, not an industry table; under {FEW} calls says little.</p>
    </>
  );
}
