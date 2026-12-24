"use client";

// Events > Big events: the events being checked now, past events with everything they saved (click one to open
// its event screen as it was), news that might be an event, side-by-side comparison, and older events to collect.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import Grid from "@/components/Grid";
import {
  ALERT_COLOUR, compareEvents, type CompareRow, eventHref, type EventRow, type FromNews, KIND_COLOUR, KIND_NAME, type Kind, lookNow,
  type Older, olderEvents, openEvent, openFromNews, overview, type Overview, rangeText, sizeText, whenText,
} from "@/lib/bigevents";
import { useEntityNames } from "@/lib/flags";
import { useSettings } from "@/lib/settings";
import { dayText } from "@/lib/format";
import { inkOn } from "@/lib/look";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const KINDS: Kind[] = ["EQ", "TC", "FL", "WF", "VO", "TS", "DR", "OT"];
const BY: Record<string, string> = { auto: "seen by the app", news: "from the news", you: "opened by you", backfill: "picked up at first start", older: "collected" };

function Dot({ kind }: { kind: Kind }) {
  return <i aria-hidden style={{ display: "inline-block", width: 9, height: 9, borderRadius: 5, marginRight: 6, background: KIND_COLOUR[kind] ?? "#666" }} />;
}

function Alert({ a }: { a: string | null | undefined }) {
  if (!a) return null;
  return <span className="chip-conf" style={{ background: ALERT_COLOUR[a] ?? "#888", color: inkOn(ALERT_COLOUR[a] ?? "#888"), marginLeft: 6 }}>{a}</span>;
}

export default function BigEventsTab() {
  const s = useSettings();
  const names = useEntityNames();
  const router = useRouter();
  const [d, setD] = useState<Overview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [kinds, setKinds] = useState<Set<Kind>>(new Set());
  const [country, setCountry] = useState("");
  const [year, setYear] = useState("");
  const [bad, setBad] = useState(false);
  const [ticked, setTicked] = useState<string[]>([]);
  const [cmp, setCmp] = useState<CompareRow[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [showOlder, setShowOlder] = useState(false);

  const load = () => overview().then((x) => { setD(x); setErr(null); }).catch((e) => setErr(errText(e)));
  useEffect(() => { load(); const t = setInterval(load, 60_000); return () => clearInterval(t); }, []);

  const keep = (r: EventRow) => (!kinds.size || kinds.has(r.kind)) && (!country || r.country === country)
    && (!year || (r.time ?? r.opened).startsWith(year))
    && (!bad || ["yellow", "orange", "red"].includes(r.alert ?? "") || (r.size?.mag ?? 0) >= 6.5)
    && (!q || `${r.name} ${r.country ? names(r.country) : ""} ${r.kind_name}`.toLowerCase().includes(q.toLowerCase()));
  const all = useMemo(() => [...(d?.open ?? []), ...(d?.past ?? [])], [d]);
  const countries = useMemo(() => [...new Set(all.map((r) => r.country).filter(Boolean) as string[])].sort((a, b) => names(a).localeCompare(names(b))), [all, names]);
  const years = useMemo(() => [...new Set(all.map((r) => (r.time ?? r.opened).slice(0, 4)))].sort().reverse(), [all]);
  const open = (d?.open ?? []).filter(keep);
  const past = (d?.past ?? []).filter(keep);
  const counts = useMemo(() => {
    const c: Partial<Record<Kind, number>> = {};
    for (const r of past) c[r.kind] = (c[r.kind] ?? 0) + 1;
    return c;
  }, [past]);

  const fromNews = async (n: FromNews) => {
    setBusy(n.key);
    try { const ev = await openFromNews(n.key); router.push(eventHref(ev.id)); } catch (e) { setErr(errText(e)); } finally { setBusy(null); }
  };
  const tick = (id: string) => setTicked((t) => (t.includes(id) ? t.filter((x) => x !== id) : [...t, id].slice(-6)));

  return (
    <Grid style={{ gap: 12 }}>
      {s.bigevents_on === false && <p className="small muted" style={{ margin: 0 }}>New events no longer open on their own and open events are not checked again (<Link href="/settings#bigevents_on">Settings &gt; Big events</Link>). You can still open one from the news, the map or the lists below.</p>}
      <div className="card">
        <div className="chips-row" style={{ alignItems: "center" }}>
          <input type="search" aria-label="Search events" placeholder="Search: place, country, kind" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: "1 1 14rem" }} />
          <button className={!kinds.size ? "on" : ""} onClick={() => setKinds(new Set())}>All kinds</button>
          {KINDS.filter((k) => all.some((r) => r.kind === k)).map((k) => (
            <button key={k} className={kinds.has(k) ? "on" : ""} aria-pressed={kinds.has(k)}
              onClick={() => setKinds((o) => { const n = new Set(o); if (n.has(k)) n.delete(k); else n.add(k); return n; })}><Dot kind={k} />{KIND_NAME[k]}</button>))}
          <select aria-label="Country" value={country} onChange={(e) => setCountry(e.target.value)}>
            <option value="">Country: any</option>{countries.map((c) => <option key={c} value={c}>{names(c)}</option>)}</select>
          <select aria-label="Year" value={year} onChange={(e) => setYear(e.target.value)}>
            <option value="">Any year</option>{years.map((y) => <option key={y} value={y}>{y}</option>)}</select>
          <label className="small"><input type="checkbox" checked={bad} onChange={(e) => setBad(e.target.checked)} /> Yellow alert or M6.5+ only</label>
        </div>
        <p className="small muted" style={{ margin: "6px 0 0" }}>
          {d?.last_look ? <>Last looked for new events {whenText(d.last_look).ago} (USGS, GeoNet, GDACS). </> : "The app has not looked for events yet (it does a few minutes after it starts). "}
          <button className="link" disabled={busy === "look"} onClick={async () => { setBusy("look"); await lookNow().catch(() => null); setTimeout(() => { load(); setBusy(null); }, 8000); }}>
            {busy === "look" ? "Looking…" : "Look now"}</button>
          {" · "}Rules and timetable in <Link href="/settings#bigevents_on">Settings</Link>. Kept in <code>{d?.folder ?? "var\\events"}</code>.
        </p>
        {d?.notes.map((n) => <p key={n} className="small warn-text">{n}</p>)}
        {err && <p className="small error">{err}</p>}
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Being checked now ({open.length})</h3>
        {!d && !err && <p className="small muted">Loading…</p>}
        {d && !open.length && <p className="small muted">No events being checked{all.length ? " match the filters" : ""}. New ones appear here as they happen.</p>}
        {open.length > 0 && <EventTable rows={open} names={names} live ticked={ticked} onTick={tick} />}
      </div>

      {!!d?.from_news.length && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>In the news, not yet an event ({d.from_news.length})</h3>
          <ul className="small" style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {d.from_news.map((n) => (
              <li key={n.key} style={{ padding: "5px 0", borderBottom: "1px solid var(--line)", display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
                <Dot kind={n.kind} /><span style={{ flex: "1 1 20rem" }}>{n.url ? <a href={n.url} target="_blank" rel="noreferrer">{n.headline}</a> : n.headline}
                  <span className="muted"> · {n.outlet ?? ""} · {dayText(n.date)} · {n.countries.map(names).join(", ")}</span></span>
                <button disabled={busy === n.key} onClick={() => fromNews(n)}>{busy === n.key ? "Opening…" : `Open as ${n.kind_name.toLowerCase()} event`}</button>
              </li>))}
          </ul>
          <p className="caption">Headlines with event words and a country that no event covers yet. Opening one looks for the official record within 2 days; with none yet, it waits and fills in later.</p>
        </div>)}

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Past events with saved data ({past.length})</h3>
        {past.length > 0 && (
          <>
            <div style={{ display: "flex", height: 14, borderRadius: 3, overflow: "hidden", margin: "4px 0" }} aria-label="Past events by kind">
              {KINDS.filter((k) => counts[k]).map((k) => <i key={k} title={`${KIND_NAME[k]}: ${counts[k]}`} style={{ width: `${(100 * counts[k]!) / past.length}%`, background: KIND_COLOUR[k] }} />)}
            </div>
            <p className="small muted" style={{ marginTop: 0 }}>{KINDS.filter((k) => counts[k]).map((k) => `${KIND_NAME[k]} ${counts[k]}`).join(" · ")}</p>
            <EventTable rows={past} names={names} ticked={ticked} onTick={tick} />
          </>)}
        {d && !past.length && <p className="small muted">None yet. Events close 30 days after they happen and stay here with every check they saved.</p>}
        <p className="caption">Click an event to open its screen; a slider there steps back through each saved check (the death estimate, news and pictures at that time).
          Tick two or more to compare them.</p>
      </div>

      {ticked.length > 0 && (
        <div className="card">
          <div className="chips-row" style={{ alignItems: "center" }}>
            <b>{ticked.length} ticked</b>
            <button disabled={ticked.length < 2} onClick={() => compareEvents(ticked).then((x) => setCmp(x.rows)).catch((e) => setErr(errText(e)))}>Compare side by side</button>
            <button className="link" onClick={() => { setTicked([]); setCmp(null); }}>Clear</button>
          </div>
          {cmp && <CompareTable rows={cmp} names={names} />}
        </div>)}

      <div className="card">
        <label><input type="checkbox" checked={showOlder} onChange={(e) => setShowOlder(e.target.checked)} /> <b>Older events, from before the app collected them</b></label>
        <p className="small muted" style={{ margin: "2px 0" }}>Deadly quakes, tsunamis and eruptions since 1900 (NOAA). Collecting one opens a lighter screen: the official numbers,
          the map, pictures where they exist (Sentinel-2 from 2015) and news only if it is still kept.</p>
        {showOlder && <OlderList names={names} countries={countries} onOpen={(id) => router.push(eventHref(id))} />}
      </div>
    </Grid>
  );
}

function EventTable({ rows, names, live, ticked, onTick }: { rows: EventRow[]; names: (id: string) => string; live?: boolean; ticked: string[]; onTick: (id: string) => void }) {
  return (
    <div className="scroll"><table className="summary-table small">
      <thead><tr><th aria-label="Tick to compare" /><th>Event</th><th>When (your time)</th><th>Size</th><th>{live ? "Deaths likely (PAGER)" : "Deaths likely"}</th>
        <th>News</th><th>Pictures</th>{live ? <><th>New</th><th>Next check</th></> : <><th>Checks kept</th><th>Report</th></>}</tr></thead>
      <tbody>{rows.map((r) => {
        const w = whenText(r.time ?? r.opened);
        return (
          <tr key={r.id}>
            <td><input type="checkbox" aria-label={`Tick ${r.name} to compare`} checked={ticked.includes(r.id)} onChange={() => onTick(r.id)} /></td>
            <td><Dot kind={r.kind} /><Link href={eventHref(r.id)} style={{ fontWeight: 600 }}>{r.name}</Link>
              <div className="muted">{r.country ? names(r.country) : ""}{r.status === "waiting" ? " · waiting for the official record" : ""} · {BY[r.opened_by] ?? r.opened_by}</div></td>
            <td>{w.local}<div className="muted">{w.ago}</div></td>
            <td>{sizeText(r)}<Alert a={r.alert} /></td>
            <td>{rangeText(r.deaths_likely)}{r.deaths_likely ? <span className="muted"> ({Math.round(r.deaths_likely.p * 100)}%)</span> : ""}</td>
            <td className="n">{r.news || ""}</td>
            <td className="n">{r.pictures ? r.pictures / 2 : ""}</td>
            {live ? <>
              <td>{r.new ? <b style={{ color: "var(--accent)" }}>{r.new} new</b> : ""}</td>
              <td>{r.next_check ? whenText(r.next_check).local : ""}</td>
            </> : <>
              <td className="n">{r.checks}{r.folder_mb ? <span className="muted"> · {r.folder_mb} MB</span> : ""}</td>
              <td><a href={`/api/v1/bigevents/${encodeURIComponent(r.id)}/report`} target="_blank" rel="noreferrer">Report</a></td>
            </>}
          </tr>);
      })}</tbody>
    </table></div>
  );
}

function CompareTable({ rows, names }: { rows: CompareRow[]; names: (id: string) => string }) {
  const line = (label: string, f: (r: CompareRow) => React.ReactNode) => <tr><th>{label}</th>{rows.map((r) => <td key={r.id}>{f(r)}</td>)}</tr>;
  return (
    <div className="scroll"><table className="summary-table small">
      <thead><tr><th /> {rows.map((r) => <th key={r.id}><Link href={eventHref(r.id)}>{r.name}</Link></th>)}</tr></thead>
      <tbody>
        {line("Country", (r) => (r.country ? names(r.country) : ""))}
        {line("When", (r) => whenText(r.time).local)}
        {line("Size", (r) => sizeText(r))}
        {line("Strongest shaking", (r) => (r.official.max_mmi ? `MMI ${r.official.max_mmi.toFixed(1)}` : ""))}
        {line("People in strong shaking (VI+)", (r) => (r.strong ? r.strong.toLocaleString() : ""))}
        {line("Deaths likely, first estimate", (r) => rangeText(r.first_deaths_likely))}
        {line("Deaths likely, last estimate", (r) => rangeText(r.deaths_likely))}
        {line("Cost likely (US$)", (r) => rangeText(r.cost_likely, " m"))}
        {line("Felt reports", (r) => (r.official.felt ? r.official.felt.toLocaleString() : ""))}
        {line("Aftershocks M4+", (r) => r.aftershocks || "")}
        {line("First picture after", (r) => r.first_picture_after ?? "")}
        {line("News items", (r) => r.news)}
      </tbody>
    </table></div>
  );
}

function OlderList({ names, countries, onOpen }: { names: (id: string) => string; countries: string[]; onOpen: (id: string) => void }) {
  const [kind, setKind] = useState<"EQ" | "VO" | "TS">("EQ");
  const [country, setCountry] = useState("");
  const [since, setSince] = useState(1990);
  const [rows, setRows] = useState<Older[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => { setRows(null); olderEvents(kind, country || undefined, since).then((x) => setRows(x.rows)).catch((e) => setErr(errText(e))); }, [kind, country, since]);
  const all = useMemo(() => [...new Set([...countries, ...(rows ?? []).map((r) => r.country).filter(Boolean) as string[]])], [countries, rows]);
  return (
    <>
      <div className="chips-row small" style={{ marginTop: 6 }}>
        {(["EQ", "TS", "VO"] as const).map((k) => <button key={k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{KIND_NAME[k]}s</button>)}
        <select aria-label="Country" value={country} onChange={(e) => setCountry(e.target.value)}><option value="">Any country</option>
          {all.sort((a, b) => names(a).localeCompare(names(b))).map((c) => <option key={c} value={c}>{names(c)}</option>)}</select>
        <label>From <input type="number" min={1900} max={2026} value={since} onChange={(e) => setSince(+e.target.value || 1900)} style={{ width: 80 }} /></label>
      </div>
      {err && <p className="small error">{err}</p>}
      {!rows && !err && <p className="small muted">Loading…</p>}
      {rows && !rows.length && <p className="small muted">None held for these choices (the NOAA list comes with refresh.bat).</p>}
      {!!rows?.length && (
        <div className="scroll" style={{ maxHeight: 420 }}><table className="summary-table small">
          <thead><tr><th>Event</th><th>Day</th><th>Country</th><th>Size</th><th>Deaths</th><th /></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={`${r.title}-${r.day}`}>
              <td>{r.title}</td><td>{dayText(r.day)}</td><td>{r.country ? names(r.country) : ""}</td><td>{r.size != null ? (kind === "VO" ? `VEI ${r.size}` : `M${r.size}`) : ""}</td>
              <td className="n">{r.deaths != null ? Math.round(r.deaths).toLocaleString() : ""}</td>
              <td>{r.kept ? <span className="muted">kept</span> : (
                <button disabled={busy === r.day + r.title} onClick={async () => {
                  setBusy(r.day + r.title);
                  try { const ev = await openEvent({ kind: r.kind, lon: r.lon, lat: r.lat, day: r.day, title: r.title, size: r.size }); onOpen(ev.id); }
                  catch (e) { setErr(errText(e)); setBusy(null); }
                }}>{busy === r.day + r.title ? "Collecting…" : "Collect"}</button>)}</td>
            </tr>))}</tbody>
        </table></div>)}
    </>
  );
}
