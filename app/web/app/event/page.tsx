"use client";

// The event screen: one big event (quake, cyclone, flood, fire, eruption) on one page: where it shook, the newest
// satellite picture after against the clearest before, the news about it, people in each level of shaking, the
// chances of deaths and cost, aftershocks, what is inside, past events near, and what the app is still waiting for.
// Checked again on a timetable; a slider steps back through every saved check.

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import AskButton from "@/components/AskButton";
import { EventMapWithWeather } from "@/components/EventWeather";
import { InsideCard } from "@/components/EventsTab";
import Grid from "@/components/Grid";
import ThenNow from "@/components/ThenNow";
import {
  ALERT_COLOUR, type BigEvent, STORM_WIND, type Storm, type Bin, checkEvent, type CheckRow, eventChecks, eventOne, eventPic, eventReport, KIND_COLOUR, MMI_COLOUR,
  rangeText, seenEvent, setEventStatus, type Snapshot, watchEventZone, whenText,
} from "@/lib/bigevents";
import { useEntityNames } from "@/lib/flags";
import { useTabName } from "@/lib/tabname";
import { askEventChange, pictureSources } from "@/lib/watches";
import { timeText, utc, dayText } from "@/lib/format";
import { inkOn } from "@/lib/look";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const pct = (p: number) => (p >= 0.995 ? ">99%" : p < 0.01 ? "<1%" : `${Math.round(p * 100)}%`);
const people = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}m` : n >= 1e4 ? `${Math.round(n / 1e3)}k` : n.toLocaleString());

export default function EventPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><EventScreen /></Suspense>;
}

function EventScreen() {
  const params = useSearchParams();
  const router = useRouter();
  const id = params.get("id") ?? "";
  const at = params.get("at") ?? undefined;
  const names = useEntityNames();
  const [ev, setEv] = useState<BigEvent | null>(null);
  useTabName(ev?.name);
  const [err, setErr] = useState<string | null>(null);
  const [checks, setChecks] = useState<CheckRow[]>([]);
  const [newAtOpen, setNewAtOpen] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const seenOnce = useRef(false);

  const load = () => eventOne(id, at).then((e) => { setEv(e); setErr(null); return e; }).catch((e) => { setErr(errText(e)); return null; });
  useEffect(() => {
    if (!id) return;
    seenOnce.current = false;
    load().then((e) => {
      if (!e || at || seenOnce.current) return;
      seenOnce.current = true;
      setNewAtOpen(e.new);
      if (e.new) setTimeout(() => { seenEvent(id).catch(() => null); }, 3000);
    });
    eventChecks(id).then((c) => setChecks(c.checks)).catch(() => setChecks([]));
    const t = setInterval(() => { if (!at) load(); }, 60_000);
    return () => clearInterval(t);
  }, [id, at]); // eslint-disable-line react-hooks/exhaustive-deps

  // while a check runs, look again every few seconds
  useEffect(() => {
    if (!ev?.working) return;
    const t = setTimeout(() => { load(); eventChecks(id).then((c) => setChecks(c.checks)).catch(() => null); }, 5000);
    return () => clearTimeout(t);
  }, [ev?.working, ev?.last_check]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!id) return <p>No event given. Open one from <Link href="/events?tab=big">Events &gt; Big events</Link>.</p>;
  if (err) return <div className="card"><p className="error">{err}</p><Link href="/events?tab=big">All big events</Link></div>;
  if (!ev) return <p className="muted">Loading the event…</p>;
  const now: Snapshot | undefined = ev.now;
  const off = now?.official ?? {};
  const w = whenText(ev.time ?? ev.opened);
  const mag = off.mag ?? ev.size?.mag;
  const alert = off.alert ?? ev.size?.alert ?? ev.size?.gdacs ?? now?.gdacs?.alert;
  const goAt = (stamp: string | null) => router.replace(`/event?id=${encodeURIComponent(id)}${stamp ? `&at=${stamp}` : ""}`);
  const latest = checks[0]?.stamp;
  const idx = at ? checks.findIndex((c) => c.stamp === at) : 0;

  return (
    <Grid className="event-screen" style={{ gap: 12 }}>
      <p className="small" style={{ margin: 0 }}><Link href="/events?tab=big">← All big events</Link></p>
      <div className="card event-head" style={{ borderLeft: `5px solid ${KIND_COLOUR[ev.kind] ?? "#666"}` }}>
        <div style={{ display: "flex", gap: "8px 18px", flexWrap: "wrap", alignItems: "center" }}>
          {mag != null && <span style={{ fontSize: "2.4rem", fontWeight: 700, lineHeight: 1 }}>M{Number(mag).toFixed(1)}</span>}
          <div style={{ flex: "1 1 22rem" }}>
            <h1 style={{ margin: 0, fontSize: "1.35rem" }}>{ev.name}</h1>
            <div className="small muted">{ev.kind_name}{ev.country ? ` · ${names(ev.country)}` : ""} · {w.local} your time{w.ago ? ` · ${w.ago}` : ""}
              {off.depth_km != null ? ` · ${Math.round(off.depth_km)} km deep` : ""}{off.felt ? ` · ${off.felt.toLocaleString()} felt reports` : ""}</div>
          </div>
          {alert && <span className="chip-conf" style={{ background: ALERT_COLOUR[alert] ?? "#888", color: inkOn(ALERT_COLOUR[alert] ?? "#888") }}>
            {off.pager?.deaths_likely ? `PAGER ${alert}: ${rangeText(off.pager.deaths_likely)} deaths most likely` : `${off.source === "gdacs" || ev.size?.gdacs ? "GDACS" : "Alert"} ${alert}`}</span>}
          {!!newAtOpen && !at && <span className="chip-conf" style={{ background: "var(--accent)" }}>{newAtOpen} new since you looked</span>}
        </div>
        <div className="chips-row small" style={{ marginTop: 8 }}>
          <button disabled={ev.working || !!at} onClick={async () => { await checkEvent(id).catch((e) => setMsg(errText(e))); setMsg("Checking every source now…"); load(); }}>
            {ev.working ? "Checking…" : "Check for newer now"}</button>
          <button disabled={ev.lon == null} onClick={async () => {
            try { const z = await watchEventZone(id); setMsg(`Watching it as the zone "${z.name}" (weekly satellite checks).`); } catch (e) { setMsg(errText(e)); }
          }}>Watch this place</button>
          <button onClick={async () => { await setEventStatus(id, ev.status === "closed" ? "open" : "closed").catch(() => null); load(); }}>
            {ev.status === "closed" ? "Check it again" : "Stop checking"}</button>
          <a href={eventReport(id)} target="_blank" rel="noreferrer">Report page</a>
          {now?.links.map((l) => <a key={l.url} href={l.url} target="_blank" rel="noreferrer">{l.label} ↗</a>)}
          <AskButton title={ev.name} entity={ev.country ?? undefined} parts={() => [{ key: "event", kind: "page", label: "Event screen", text: aboutText(ev) }]} />
        </div>
        <p className="small muted" style={{ margin: "6px 0 0" }}>
          {ev.status === "closed" ? "No longer checked (kept as it was). " : ev.next_check ? `Next check ${whenText(ev.next_check).local}. ` : ""}
          {ev.checks} check{ev.checks === 1 ? "" : "s"} kept{ev.last_check ? `, last ${whenText(ev.last_check).ago}` : ""}. Kept in <code>{ev.folder}</code>.
        </p>
        {msg && <p className="small">{msg}</p>}
        {ev.status === "waiting" && <p className="small warn-text">Waiting for the official record: the news came first. The next check looks again
          {ev.words?.countries?.length ? ` (${ev.words.countries.map(names).join(", ")}, round ${dayText(ev.words.day)})` : ""}.</p>}
        {checks.length > 1 && (
          <div className="chips-row small" style={{ marginTop: 6, alignItems: "center" }}>
            <label htmlFor="ev-at">As it was at check</label>
            <input id="ev-at" type="range" min={0} max={checks.length - 1} value={checks.length - 1 - Math.max(0, idx)} style={{ flex: "1 1 200px" }}
              onChange={(e) => { const c = checks[checks.length - 1 - +e.target.value]; goAt(c.stamp === latest ? null : c.stamp); }} />
            <span>{whenText(checks[Math.max(0, idx)]?.at).local}{at ? "" : " (latest)"}</span>
            {at && <button className="link" onClick={() => goAt(null)}>Back to latest</button>}
          </div>)}
        {now?.changes && now.changes.length > 0 && now.changes[0] !== "First check." && (
          <ul className="small" style={{ margin: "6px 0 0" }}>{now.changes.map((c) => <li key={c}>{c}</li>)}</ul>)}
        {now?.notes.map((n) => <p key={n} className="caption warn-text">{n}</p>)}
      </div>

      {!now && <div className="card"><p className="small muted">{ev.working ? "The first check is running: official figures, news and pictures will show here in a minute or two." : "Not checked yet."}</p></div>}

      {now && (
        <>
          <div className="event-grid">
            <div className="card">
              <h3 style={{ marginTop: 0 }}>{ev.kind === "EQ" ? "Where it shook" : now.storm ? "The storm's path" : "Where it is"}</h3>
              {ev.lon != null && ev.lat != null ? <EventMapWithWeather ev={ev} snap={now} />
                : <p className="small muted">No place yet.{ev.kind === "TC" ? " The storm's path shows once GDACS's record of it is matched (each check looks again)." : ""}</p>}
              {now.storm && <StormKey storm={now.storm} />}
              {ev.guessed && <p className="caption warn-text" style={{ margin: "4px 0 0" }}>Placed at {ev.guessed.name}, the place the headline names
                ({ev.guessed.found}, found by OpenStreetMap). This is not an official point; the official record replaces it if one turns up.</p>}
              <p className="caption">{off.shaking ? "USGS ShakeMap lines of equal shaking (colours by level); " : ""}{off.aftershocks?.length ? `${off.aftershocks.length} ${off.aftershocks.length === 1 ? "aftershock" : "aftershocks"} of magnitude 4+ as circles; ` : ""}the star is the {ev.kind === "EQ" ? "epicentre" : "event's point"}.</p>
              {off.shaking && <ShakeKey />}
            </div>
            <div className="card event-news">
              <h3 style={{ marginTop: 0 }}>News about it ({now.news.length})</h3>
              {!now.news.length && <p className="small muted">No news matched yet. Each check searches GDELT (65 languages) and Google News for this place, and matches the Briefing&apos;s news (feeds, Wikipedia, ReliefWeb). Small events often have none.</p>}
              <ul className="small" style={{ listStyle: "none", padding: 0, margin: 0 }}>
                {now.news.slice(0, 30).map((n) => {
                  const nw = whenText(n.time ?? n.date);
                  const fresh = ev.seen && (n.time ?? n.date) > ev.seen;
                  return (
                    <li key={n.key} style={{ padding: "5px 0", borderBottom: "1px solid var(--line)" }}>
                      {fresh && <b style={{ color: "var(--accent)", fontSize: "0.75rem" }}>NEW </b>}
                      {n.url ? <a href={n.url} target="_blank" rel="noreferrer" style={{ fontWeight: 600 }}>{n.headline}</a> : <b>{n.headline}</b>}
                      <div className="muted">{n.outlet ?? n.source} · {n.time ? nw.ago || nw.local : n.date}{n.lang ? ` · in ${n.lang}` : ""}
                        {n.source === "gdelt_search" ? " · found by GDELT" : n.source === "google_news" ? " · found by Google News" : ""}{n.opened_it ? " · the item that opened this event" : ""}</div>
                    </li>);
                })}
              </ul>
            </div>
          </div>

          <section className="event-sat" aria-label="Satellite pictures">
            <h3>Satellite: newest after against clearest before</h3>
            <Pictures ev={ev} snap={now} />
          </section>

          <div className="event-cards">
            {!!off.pager?.exposure?.length && (
              <div className="card"><h3 style={{ marginTop: 0 }}>People in each level of shaking</h3>
                <Bars rows={off.pager.exposure.map((r) => ({ label: `${r.roman} ${r.words}`, value: r.people, text: people(r.people), colour: MMI_COLOUR[r.mmi] }))} />
                <p className="caption">USGS PAGER{off.pager.by_country && off.pager.by_country.length > 1 ? `; strong shaking in ${off.pager.by_country.length} countries` : ""}.</p></div>)}
            {!!off.pager?.deaths?.length && (
              <div className="card"><h3 style={{ marginTop: 0 }}>Chances of deaths and cost</h3>
                <Chances bins={off.pager.deaths} unit="deaths" />
                {!!off.pager.cost_musd?.length && <Chances bins={off.pager.cost_musd} unit="US$ m" />}
                <p className="caption">USGS PAGER estimates, not counts. {now.gdp && off.pager.cost_likely ? `GDP of ${ev.country ? names(ev.country) : "the country"} ${now.gdp.year}: US$${Math.round(now.gdp.usd / 1e9).toLocaleString()} bn.` : ""}</p></div>)}
            {ev.kind === "EQ" && (off.aftershock_forecast || off.aftershocks) && (
              <div className="card"><h3 style={{ marginTop: 0 }}>Aftershocks</h3><Aftershocks snap={now} /></div>)}
            <div className="card"><h3 style={{ marginTop: 0 }}>Still waiting for</h3>
              <table className="summary-table small"><tbody>{now.waiting.map((x) => (
                <tr key={x.what}><td>{x.what}{x.note ? <div className="muted">{x.note}</div> : null}</td>
                  <td style={{ color: x.done ? "var(--good, #2f9e44)" : "var(--warn, #b7791f)", fontWeight: 600, whiteSpace: "nowrap" }}>
                    {x.done ? (x.when ?? "in") : x.due ? `due ~${whenText(x.due).local.replace(/\s\d\d:\d\d$/, "")}` : "not yet"}</td></tr>))}
                {ev.next_check && ev.status !== "closed" && <tr><td>Next check</td><td>{whenText(ev.next_check).local}</td></tr>}
              </tbody></table></div>
          </div>

          <div className="event-cards">
            {now.so_what.length > 0 && (
              <div className="card"><h3 style={{ marginTop: 0 }}>So what</h3>
                <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>{now.so_what.map((x) => <li key={x}>{x}</li>)}</ul>
                <p className="caption">Worked out from the figures by simple rules, not AI.</p></div>)}
            {now.inside && <InsideCard d={now.inside} />}
            {(now.past?.count || off.pager?.past?.length) ? (
              <div className="card"><h3 style={{ marginTop: 0 }}>Past {ev.kind === "VO" ? "eruptions" : "quakes"} near here</h3>
                {now.past && <p className="small" style={{ margin: "2px 0" }}>{now.past.count} deadly ones within {ev.kind === "VO" ? 50 : 300} km{now.past.first ? ` since ${dayText(now.past.first)}` : ""}, {now.past.deaths.toLocaleString()} deaths in all.</p>}
                <table className="summary-table small"><tbody>
                  {(now.past?.worst ?? []).map((p) => <tr key={`${p.year}${p.title}`}><td>{p.year}</td><td>{p.title} <span className="muted">{p.km} km away</span></td>
                    <td className="n">{p.deaths ? `${Math.round(p.deaths).toLocaleString()} ${Math.round(p.deaths) === 1 ? "death" : "deaths"}` : p.size != null ? `M${p.size}` : ""}</td></tr>)}
                  {!now.past && (off.pager?.past ?? []).map((p) => <tr key={p.time}><td>{p.time.slice(0, 4)}</td><td>M{p.mag} <span className="muted">{p.km} km away, shaking {p.mmi}</span></td>
                    <td className="n">{p.deaths ? `${Math.round(p.deaths).toLocaleString()} ${Math.round(p.deaths) === 1 ? "death" : "deaths"}` : ""}</td></tr>)}
                </tbody></table>
                <p className="caption">{now.past ? "NOAA's significant earthquakes and eruptions" : "USGS PAGER's past quakes near here"}.</p></div>) : null}
            {(now.ems?.length || now.gdacs) ? (
              <div className="card"><h3 style={{ marginTop: 0 }}>Emergency mapping and alerts</h3>
                {now.gdacs && <p className="small">GDACS {now.gdacs.alert} alert{now.gdacs.severity ? `: ${now.gdacs.severity}` : ""}{now.gdacs.page && <> · <a href={now.gdacs.page} target="_blank" rel="noreferrer">GDACS report</a></>}</p>}
                {now.ems?.map((e) => <p key={e.code} className="small"><a href={e.page} target="_blank" rel="noreferrer">{e.code}</a> {e.name} <span className="muted">{e.when}</span>
                  {" · "}<Link href={`/spotting?tab=events&event=${encodeURIComponent(e.code)}`}>outlines on the pictures</Link></p>)}
              </div>) : null}
          </div>
        </>
      )}
    </Grid>
  );
}

function aboutText(ev: BigEvent): string {
  const n = ev.now;
  const o = n?.official ?? {};
  return [
    `${ev.name} (${ev.kind_name}), ${ev.time ?? ""}, ${ev.country ?? ""}.`,
    o.mag ? `Magnitude ${o.mag}, depth ${o.depth_km} km, PAGER ${o.alert ?? "none"}, felt reports ${o.felt ?? 0}.` : "",
    o.pager?.exposure?.length ? `People in shaking: ${o.pager.exposure.map((r) => `${r.roman} ${r.people}`).join(", ")}.` : "",
    o.pager?.deaths?.length ? `Death chances: ${o.pager.deaths.map((b) => `${b.min}-${b.max}: ${Math.round(b.p * 100)}%`).join(", ")}.` : "",
    ...(n?.so_what ?? []),
    n?.news.length ? `News: ${n.news.slice(0, 12).map((x) => `${x.headline} (${x.outlet ?? x.source}, ${dayText(x.date)})`).join("; ")}.` : "",
  ].filter(Boolean).join("\n");
}

function Bars({ rows }: { rows: { label: string; value: number; text: string; colour?: string }[] }) {
  const most = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div className="ev-bars small">{rows.map((r) => (
      <div key={r.label} className="ev-bar"><span>{r.label}</span>
        <i style={{ width: `${Math.max(1, (100 * r.value) / most)}%`, background: r.colour ?? "var(--accent)" }} /><b>{r.text}</b></div>))}
    </div>
  );
}

function Chances({ bins, unit }: { bins: Bin[]; unit: string }) {
  const show = bins.filter((b) => b.p >= 0.01);
  const f = (v: number) => (v >= 1e6 ? `${v / 1e6}m` : v >= 1e3 ? `${(v / 1e3).toLocaleString()}k` : v.toLocaleString());
  return (
    <div className="ev-bars small" style={{ marginBottom: 6 }}>{show.map((b) => (
      <div key={`${unit}${b.min}`} className="ev-bar"><span>{b.min === 0 ? `Under ${f(b.max)}` : `${f(b.min)}-${f(b.max)}`} {unit}</span>
        <i style={{ width: `${Math.max(1, b.p * 100)}%`, background: ALERT_COLOUR[b.colour ?? ""] ?? "var(--accent)" }} /><b>{pct(b.p)}</b></div>))}
    </div>
  );
}

function Aftershocks({ snap }: { snap: Snapshot }) {
  const o = snap.official;
  const fc = o.aftershock_forecast;
  const mags = fc ? [...new Set(fc.windows.flatMap((w) => w.chances.map((c) => c.mag)))].filter((m) => m >= 5) : [];
  const wk = fc?.windows.find((w) => /week/i.test(w.window));
  const six = wk?.chances.find((c) => c.mag === 6);
  return (
    <>
      {six && <p style={{ margin: "2px 0" }}><span style={{ fontSize: "1.7rem", fontWeight: 700 }}>{pct(six.p)}</span> <span className="small muted">chance of a magnitude 6+ in the week</span></p>}
      {fc && (
        <table className="summary-table small"><thead><tr><th>Chance of one or more</th>{fc.windows.map((w) => <th key={w.window}>{w.window}</th>)}</tr></thead>
          <tbody>{mags.map((m) => <tr key={m}><td>M{m}+</td>{fc.windows.map((w) => { const c = w.chances.find((x) => x.mag === m); return <td key={w.window} className="n">{c ? pct(c.p) : ""}</td>; })}</tr>)}</tbody>
        </table>)}
      <p className="caption">{fc ? `USGS aftershock forecast of ${whenText(fc.made).local}. ` : "USGS has not made an aftershock forecast for this quake (yet). "}
        {o.aftershocks ? `${o.aftershocks.length} ${o.aftershocks.length === 1 ? "aftershock" : "aftershocks"} of 4+ so far${o.aftershocks.length ? `, biggest M${Math.max(...o.aftershocks.map((a) => a.mag))}` : ""}.` : ""}</p>
    </>
  );
}

function ShakeKey() {
  return (
    <div className="small" style={{ display: "flex", gap: 2, flexWrap: "wrap", marginTop: 2 }} aria-label="Shaking colours">
      {[4, 5, 6, 7, 8, 9].map((m) => <span key={m} style={{ background: MMI_COLOUR[m], color: m >= 9 ? "#fff" : "#222", padding: "0 6px", borderRadius: 3 }}>
        {["IV light", "V moderate", "VI strong", "VII very strong", "VIII severe", "IX+ violent"][m - 4]}</span>)}
    </div>
  );
}

function Pictures({ ev, snap }: { ev: BigEvent; snap: Snapshot }) {
  const extra = useMemo(() => pictureSources(snap.pictures ?? []), [snap.pictures]);
  const [sharp, setSharp] = useState(false); // Maxar's before and after in place of Sentinel-2's
  const pair = useMemo(() => {
    const p = sharp && snap.maxar_pair ? snap.maxar_pair : snap.pair;
    return p ? [`event:${p[0]}`, `event:${p[1]}`] as [string, string] : null;
  }, [snap.pair, snap.maxar_pair, sharp]);
  const maxarPics = (snap.pictures ?? []).filter((p) => p.kind === "maxar");
  const saved = snap.saved_pics ?? [];
  const pairs: { before?: typeof saved[number]; after?: typeof saved[number] }[] = [];
  for (const p of saved) {
    const k = p.file.split("-")[0];
    let row = pairs.find((x) => (x.before ?? x.after)?.file.split("-")[0] === k);
    if (!row) { row = {}; pairs.push(row); }
    row[p.side] = p;
  }
  const strip = (snap.pictures ?? []).filter((p) => p.kind === "sentinel-2" || p.kind === "sentinel-1" || p.kind === "maxar");
  if (ev.lon == null || ev.lat == null) return <div className="card"><p className="small muted" style={{ margin: 0 }}>No place yet.</p></div>;
  return (
    <>
      {!snap.pictures?.length && <div className="card"><p className="small muted" style={{ margin: 0 }}>No pictures listed yet (or pictures are off in Settings &gt; Big events).</p></div>}
      {!!snap.pictures?.length && (
        <ThenNow key={`${ev.id}-${snap.at}-${sharp}`} start={{ lon: ev.lon, lat: ev.lat, zoom: sharp ? 15 : ev.kind === "EQ" || ev.kind === "WF" ? 12 : 10 }} places={false}
          extra={extra} pair={pair} onTimelapse={() => {}}
          onAsk={(lon, lat, zoom, a, b) => void askEventChange(lon, lat, zoom, a, b, `${ev.name}, ${ev.time ?? ""}`)} />)}
      {strip.length > 0 && (
        <div className="ev-strip" aria-label="Pictures available, before and after">
          {strip.map((p) => <i key={p.id} title={p.label} className={`${p.kind === "sentinel-1" ? "radar" : p.kind === "maxar" ? "sharp" : "clear"} ${p.side}`} />)}
          <span className="small muted">{strip.filter((p) => p.side === "before").length} before · {strip.filter((p) => p.side === "after").length} after (green clear, blue radar{maxarPics.length ? ", purple Maxar 30-50 cm" : ""})</span>
        </div>)}
      {maxarPics.length > 0 && (
        <div className="chips-row small" style={{ margin: "0 0 6px" }}>
          <span><b>Maxar released {maxarPics.length} sharp picture{maxarPics.length > 1 ? "s" : ""}</b> of this place ({[...new Set(maxarPics.map((p) => p.when))].join(", ")}){maxarPics.some((p) => p.new) ? " · new" : ""}.</span>
          {snap.maxar_pair ? <button className={sharp ? "on" : ""} aria-pressed={sharp} onClick={() => setSharp((v) => !v)}>{sharp ? "Back to Sentinel-2" : "Show Maxar's before and after"}</button>
            : <span className="muted">Pick them under Before or After (Maxar has {maxarPics.some((p) => p.side === "after") ? "no picture before" : "no picture after yet"}).</span>}
        </div>)}
      {pairs.length > 0 && (
        <details className="small" style={{ marginTop: 6 }}>
          <summary>Saved picture pairs ({pairs.length})</summary>
          {pairs.slice().reverse().map((x, i) => (
            <div key={i} style={{ display: "flex", gap: 6, marginTop: 6, flexWrap: "wrap" }}>
              {(["before", "after"] as const).map((side) => x[side] && (
                <figure key={side} style={{ margin: 0, flex: "1 1 160px" }}>
                  <a href={eventPic(ev.id, x[side]!.file)} target="_blank" rel="noreferrer"><img src={eventPic(ev.id, x[side]!.file)} alt={`${side}: ${x[side]!.label}`} style={{ width: "100%", borderRadius: 4 }} /></a>
                  <figcaption className="caption">{side === "before" ? "Before" : "After"}: {x[side]!.label}</figcaption>
                </figure>))}
            </div>))}
        </details>)}
      <p className="caption">Newest clear Sentinel-2 picture after, clearest in the weeks before (else radar); drag the line to swipe. Dates are the pictures&apos; own.</p>
    </>
  );
}

// What the storm's lines and areas mean, and where they come from.
function StormKey({ storm }: { storm: Storm }) {
  const cats = [...new Set(storm.track.features.filter((f) => !f.properties?.forecast).map((f) => String(f.properties?.cat_name ?? "")))].filter(Boolean);
  const ahead = storm.track.features.some((f) => f.properties?.forecast);
  return (
    <div className="small" style={{ marginTop: 6 }}>
      <div className="chips-row" style={{ alignItems: "center", gap: "4px 12px" }}>
        <span><svg width="26" height="8" aria-hidden><line x1="1" y1="4" x2="25" y2="4" stroke="#1d4ed8" strokeWidth="2.5" /></svg> track</span>
        {ahead && <span><svg width="26" height="8" aria-hidden><line x1="1" y1="4" x2="25" y2="4" stroke="#1d4ed8" strokeWidth="2.2" strokeDasharray="4 3" /></svg> forecast</span>}
        {storm.cone && <span><svg width="16" height="12" aria-hidden><rect x="1" y="1" width="14" height="10" fill="#fff" stroke="#334" strokeDasharray="3 2" /></svg> where it may go</span>}
        {STORM_WIND.filter((w) => storm.wind.features.some((f) => f.properties?.level === w.level)).map((w) => (
          <span key={w.level}><svg width="16" height="12" aria-hidden><rect x="1" y="1" width="14" height="10" fill={w.colour} fillOpacity="0.3" stroke={w.colour} /></svg> {w.label}</span>))}
      </div>
      <p className="caption" style={{ margin: "4px 0 0" }}>
        {storm.name}{storm.severity ? `: ${storm.severity}` : ""}{cats.length ? `; reached ${cats.join(", ").toLowerCase()}` : ""}. Track points every 12 hours (UTC);
        coloured areas are where winds reached that speed. GDACS{storm.source ? ` from ${storm.source}` : ""}{storm.modified ? `, updated ${timeText(utc(storm.modified))}` : ""}.
        {storm.page && <> <a href={storm.page} target="_blank" rel="noreferrer">GDACS report ↗</a></>}
      </p>
    </div>
  );
}
