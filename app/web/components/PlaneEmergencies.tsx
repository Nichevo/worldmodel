"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api, type PlaneEmergency } from "@/lib/api";
import { useSettings } from "@/lib/settings";
import { mapLayersHref } from "@/lib/workspace";

const CODE_NOTE: Record<string, string> = {
  "7700": "General emergency: most end in an ordinary landing (a sick passenger, a warning light)",
  "7600": "Radio failure: the crew cannot talk to air traffic control and follow set rules",
  "7500": "Unlawful interference: very often a mistyped code the crew corrects within a minute",
};
const CODE_COLOUR: Record<string, string> = { "7700": "#c92a2a", "7600": "#e8590c", "7500": "#6250d6" };
const CHECK_LABEL: Record<string, string> = {
  confirmed: "Backed up by a second source", repeated: "Heard again over minutes", once: "Heard once, not backed up", contradicted: "Likely false reading",
};
const CHECK_COLOUR: Record<string, string> = { confirmed: "#1b8a4b", repeated: "#2a78d6", once: "#868e96", contradicted: "#adb5bd" };
const OUTCOME_LABEL: Record<string, string> = {
  planned: "Landed at planned destination", diverted: "Diverted", returned: "Returned to where it set off", landed: "Landed (route not known)",
  landed_unlisted: "Came down away from listed airports", flying: "Still flying", lost: "Lost from view in the air", unknown: "No positions saved",
};
const OUTCOME_COLOUR: Record<string, string> = {
  planned: "#1b8a4b", diverted: "#e8590c", returned: "#2a78d6", landed: "#1baf7a", landed_unlisted: "#eda100", flying: "#6250d6", lost: "#868e96", unknown: "#ced4da",
};
const LANDED = ["planned", "diverted", "returned", "landed"];
const n = (v: number) => v.toLocaleString("en");
const pct = (a: number, b: number) => (b ? `${Math.round((a / b) * 100)}%` : "—");

type Part = { id: keyof typeof PARTS; title: string };
const PARTS = {
  code: (r: PlaneEmergency) => r.code,
  check: (r: PlaneEmergency) => r.check?.state ?? "once",
  outcome: (r: PlaneEmergency) => r.outcome?.kind ?? "unknown",
  over: (r: PlaneEmergency) => r.over?.name ?? "Not known",
  country: (r: PlaneEmergency) => r.country ?? "Not known",
  airline: (r: PlaneEmergency) => r.airline ?? "No airline (private, military, other)",
  type: (r: PlaneEmergency) => r.model ?? r.type ?? "Not known",
};
const PART_LIST: Part[] = [
  { id: "code", title: "Code" }, { id: "outcome", title: "What became of it" }, { id: "check", title: "Backed up?" },
  { id: "over", title: "Where (country below)" }, { id: "country", title: "Plane's country (registration)" },
  { id: "airline", title: "Airline" }, { id: "type", title: "Plane type" },
];
const label = (part: string, key: string) =>
  part === "check" ? CHECK_LABEL[key] ?? key : part === "outcome" ? OUTCOME_LABEL[key] ?? key : part === "code" ? `${key} ${CODE_NOTE[key]?.split(":")[0] ?? ""}` : key;
const colour = (part: string, key: string) =>
  part === "code" ? CODE_COLOUR[key] : part === "check" ? CHECK_COLOUR[key] : part === "outcome" ? OUTCOME_COLOUR[key] : "var(--series-1, #2a78d6)";

type Show = "real" | "backed" | "all";

// Planes heard squawking an emergency code in the last days: counts at the top, then each one
// with whether a second source backs it up and what became of it.
export default function PlaneEmergencies() {
  const on = useSettings().plane_emergencies !== false;
  const [days, setDays] = useState(7);
  const [d, setD] = useState<Awaited<ReturnType<typeof api.emergencies>> | null>(null);
  const [failed, setFailed] = useState(false);
  const [show, setShow] = useState<Show>("real");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [find, setFind] = useState("");
  const [allParts, setAllParts] = useState<Record<string, boolean>>({});
  const [limit, setLimit] = useState(200);
  useEffect(() => {
    let live = true;
    setD(null);
    const load = () => api.emergencies(days).then((r) => { if (live) { setD(r); setFailed(false); } }).catch(() => live && setFailed(true));
    load();
    const t = setInterval(() => { if (!document.hidden) load(); }, 180_000);
    return () => { live = false; clearInterval(t); };
  }, [days]);

  const all = d?.rows ?? [];
  const falseN = all.filter((r) => r.check?.state === "contradicted").length;
  const shown = useMemo(() => all.filter((r) => {
    const st = r.check?.state ?? "once";
    if (show === "real" && st === "contradicted") return false;
    if (show === "backed" && st !== "confirmed" && st !== "repeated") return false;
    for (const [k, v] of Object.entries(filters)) if (PARTS[k as keyof typeof PARTS](r) !== v) return false;
    const q = find.trim().toLowerCase();
    if (q && ![r.callsign, r.airline, r.reg, r.model, r.type, r.id, r.over?.name, r.outcome?.label].some((x) => x?.toLowerCase().includes(q))) return false;
    return true;
  }), [all, show, filters, find]);

  const count = (k: string) => shown.filter((r) => (r.outcome?.kind ?? "unknown") === k).length;
  const landed = LANDED.reduce((s, k) => s + count(k), 0);
  const backed = shown.filter((r) => r.check?.state === "confirmed" || r.check?.state === "repeated").length;
  const reports = shown.filter((r) => r.report).length;

  return (
    <section className="card">
      <div className="card-head">
        <h3>Plane emergencies</h3>
      </div>
      <div className="table-tools small">
        <label>In the last <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="How many days">
          {[1, 3, 7, 14, 30, 90, 365].map((v) => <option key={v} value={v}>{v === 1 ? "day" : `${v} days`}</option>)}
        </select></label>
        <label>Show <select value={show} onChange={(e) => setShow(e.target.value as Show)}>
          <option value="real">Leave out likely false readings</option>
          <option value="backed">Only ones backed up by a second source</option>
          <option value="all">Every reading</option>
        </select></label>
        <label>Find <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Callsign, airline, registration, place" style={{ width: 200 }} /></label>
        {Object.entries(filters).map(([k, v]) => (
          <button key={k} className="small" onClick={() => setFilters((c) => { const x = { ...c }; delete x[k]; return x; })} title="Remove this filter">
            {PART_LIST.find((p) => p.id === k)?.title}: {label(k, v)} ×</button>))}
        {Object.keys(filters).length > 0 && <button className="link small" onClick={() => setFilters({})}>Clear filters</button>}
      </div>
      {!on && <p className="small muted">Switched off in Settings &gt; Transport, so nothing new is written.</p>}
      {failed && <p className="small">Could not read the list: is the app&apos;s server running?</p>}
      {!d && !failed && <p className="small muted">Reading the emergencies and working out what became of them…</p>}
      {d && (
        <>
          <div className="tiles" style={{ margin: "8px 0", gridTemplateColumns: "repeat(auto-fill, minmax(135px, 1fr))" }}>
            <Tile label="Emergencies" value={n(shown.length)}
              note={show === "all" ? `${n(falseN)} of them look false` : falseN ? `${n(falseN)} likely false readings left out` : undefined} />
            <div className="card tile htile">
              <div className="label">By code</div>
              <div className="value" style={{ fontSize: "1.25rem" }}>
                {["7700", "7600", "7500"].map((c, i) => <span key={c}>{i ? " · " : ""}<span style={{ color: CODE_COLOUR[c] }}>{n(shown.filter((r) => r.code === c).length)}</span></span>)}
              </div>
              <div className="small muted">7700 · 7600 · 7500</div>
            </div>
            <Tile label="Backed up by a second source" value={pct(backed, shown.length)} note={`${n(backed)} of ${n(shown.length)}`} />
            <Tile label="Landed" value={pct(landed, shown.length)} note={`${n(count("planned"))} at their destination`} colour={OUTCOME_COLOUR.planned} />
            <Tile label="Diverted" value={n(count("diverted"))} colour={OUTCOME_COLOUR.diverted} />
            <Tile label="Returned" value={n(count("returned"))} colour={OUTCOME_COLOUR.returned} />
            <Tile label="Not known yet" value={n(shown.length - landed)} note="still flying, lost from view or no positions" />
            <Tile label="With a news report" value={n(reports)} note="Aviation Herald" />
          </div>
          <ByDay rows={shown} days={days} />
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(270px, 1fr))", gap: 16, margin: "8px 0" }}>
            {PART_LIST.map((part) => {
              const counts = new Map<string, number>();
              for (const r of shown) { const k = PARTS[part.id](r); counts.set(k, (counts.get(k) ?? 0) + 1); }
              const rows = [...counts.entries()].sort((a, b) => b[1] - a[1]);
              const top = Math.max(1, ...rows.map((r) => r[1]));
              const many = allParts[part.id] ? rows : rows.slice(0, 8);
              return (
                <div key={part.id}>
                  <h4 className="small" style={{ margin: "4px 0" }}>{part.title}</h4>
                  {!rows.length ? <p className="small muted">None.</p> : (
                    <table className="small" style={{ width: "100%" }}><tbody>
                      {many.map(([k, v]) => (
                        <tr key={k} onClick={() => setFilters((c) => ({ ...c, [part.id]: k }))} style={{ cursor: "pointer" }} title="Show only these">
                          <td style={{ maxWidth: 160, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={label(part.id, k)}>{label(part.id, k)}</td>
                          <td style={{ width: 60 }}><div style={{ height: 8, width: `${(v / top) * 100}%`, background: colour(part.id, k), borderRadius: 2 }} /></td>
                          <td style={{ textAlign: "right" }}>{n(v)}</td>
                          <td className="muted" style={{ textAlign: "right", width: 36 }}>{pct(v, shown.length)}</td>
                        </tr>))}
                    </tbody></table>)}
                  {rows.length > 8 && <button className="link small" onClick={() => setAllParts((c) => ({ ...c, [part.id]: !c[part.id] }))}>
                    {allParts[part.id] ? "Show top 8" : `Show all ${n(rows.length)}`}</button>}
                </div>);
            })}
          </div>
          <p className="caption">Click a row to show only those; the counts and list below follow.</p>

          {!shown.length ? <p className="small muted">None heard in this time{all.length ? " with these choices" : ""}.</p> : (
            <div style={{ overflowX: "auto" }}><table className="small">
              <thead><tr><th>When</th><th>Code</th><th>Backed up?</th><th>Flight</th><th>Plane</th><th>Where</th><th>What became of it</th><th>Reports</th></tr></thead>
              <tbody>{shown.slice(0, limit).map((r) => <Row key={`${r.id}-${r.code}-${r.at}`} r={r} />)}</tbody>
            </table></div>)}
          {shown.length > limit && <button className="small" onClick={() => setLimit(limit + 500)}>Show more ({n(shown.length - limit)} not shown)</button>}

          <details className="small" style={{ marginTop: 8 }}>
            <summary>How these are worked out</summary>
            <ul className="small">
              {Object.entries(CODE_NOTE).map(([c, t]) => <li key={c}><b style={{ color: CODE_COLOUR[c] }}>{c}</b> {t}.</li>)}
              <li><b>Backed up?</b> OpenSky&apos;s squawk code is often wrong for a single answer, so each one it reports is asked of adsb.lol straight away,
                and adsb.lol&apos;s own lists of planes squawking each code are read every 3 minutes. &quot;Likely false reading&quot; means adsb.lol heard the
                same plane squawking an ordinary code at that moment. &quot;Heard again&quot; means OpenSky reported the code in answers minutes apart.</li>
              <li><b>What became of it</b> is <i>estimated</i> from this plane&apos;s positions saved here after the emergency: the last one low down near an
                airport with scheduled flights counts as a landing there, compared with the route its callsign usually flies (adsbdb) and the airport it
                took off from. Positions are saved every 5 minutes with an OpenSky API client, hourly without, so a landing can be missed.
                {" "}<i>Record</i> means OpenSky&apos;s own flight record (built overnight; only with an OpenSky API client{d.opensky_client ? "" : ", which is not set in Settings > Keys"}).</li>
              <li><b>Reports</b>: Aviation Herald headlines with the same airline, plane type and day (a day either side) are matched; check it is the same flight.
                {d.reports_read_at ? ` Front page last read ${new Date(d.reports_read_at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}.` : " Not read yet (every 6 hours while the app runs)."}
                {" "}Accident investigators publish weeks or months later; the links search them by hand.</li>
              {!d.checks_on && <li>Checks are switched off in Settings &gt; Transport, so nothing is backed up and outcomes come only from saved positions.</li>}
              {d.check_error && <li>Last check problem: {d.check_error}.</li>}
              {d.reports_error && <li>Aviation Herald: {d.reports_error}.</li>}
            </ul>
          </details>
        </>
      )}
      <p className="small"><Link href={mapLayersHref("F")}>Planes now on the map</Link> (planes in an emergency have a red ring)</p>
    </section>
  );
}

function Tile({ label, value, note, colour }: { label: string; value: string; note?: string; colour?: string }) {
  return (
    <div className="card tile htile">
      <div className="label">{label}</div>
      <div className="value" style={colour ? { color: colour } : undefined}>{value}</div>
      {note ? <div className="small muted">{note}</div> : null}
    </div>
  );
}

// Emergencies a day, stacked by code, with the count over each bar.
function ByDay({ rows, days }: { rows: PlaneEmergency[]; days: number }) {
  const span = Math.min(days, 90);
  const keys: string[] = [];
  const today = new Date();
  for (let i = span - 1; i >= 0; i--) {
    const t = new Date(today.getFullYear(), today.getMonth(), today.getDate() - i);
    keys.push(t.toLocaleDateString("en-CA"));
  }
  const by = new Map<string, Record<string, number>>(keys.map((k) => [k, {}]));
  for (const r of rows) {
    const k = new Date(r.at * 1000).toLocaleDateString("en-CA");
    const c = by.get(k);
    if (c) c[r.code] = (c[r.code] ?? 0) + 1;
  }
  const tot = (c: Record<string, number>) => Object.values(c).reduce((a, b) => a + b, 0);
  const top = Math.max(1, ...[...by.values()].map(tot));
  if (span < 2) return null;
  return (
    <div style={{ margin: "4px 0 8px" }}>
      <h4 className="small" style={{ margin: "4px 0" }}>A day (your time)</h4>
      <div style={{ display: "flex", alignItems: "flex-end", gap: 2, height: 110, overflowX: "auto" }}>
        {keys.map((k) => {
          const c = by.get(k)!;
          const t = tot(c);
          return (
            <div key={k} style={{ flex: "1 0 14px", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "flex-end", height: "100%" }}
              title={`${k}: ${t} (${["7700", "7600", "7500"].map((x) => `${x} ${c[x] ?? 0}`).join(", ")})`}>
              {t > 0 && span <= 31 && <span className="caption" style={{ fontSize: 10 }}>{t}</span>}
              <div style={{ width: "100%", display: "flex", flexDirection: "column-reverse", height: `${(t / top) * 80}%` }}>
                {["7700", "7600", "7500"].map((x) => c[x] ? <div key={x} style={{ flex: c[x], background: CODE_COLOUR[x] }} /> : null)}
              </div>
            </div>);
        })}
      </div>
      <div className="caption" style={{ display: "flex", justifyContent: "space-between" }}><span>{keys[0]}</span><span>{keys[keys.length - 1]}</span></div>
    </div>
  );
}

function Row({ r }: { r: PlaneEmergency }) {
  const o = r.outcome;
  const st = r.check?.state ?? "once";
  const dim = st === "contradicted";
  return (
    <tr style={dim ? { opacity: 0.6 } : undefined}>
      <td style={{ whiteSpace: "nowrap" }}>{new Date(r.at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</td>
      <td style={{ color: CODE_COLOUR[r.code] ?? "#c92a2a", fontWeight: 600 }} title={r.what}>{r.code}</td>
      <td title={r.check?.note ?? undefined}><span style={{ color: CHECK_COLOUR[st] }}>●</span> {r.check?.label ?? "Heard once"}
        {r.check?.note && <div className="caption">{r.check.note}</div>}</td>
      <td>{[r.callsign, r.airline].filter(Boolean).join(" · ") || r.id}</td>
      <td>{[r.model ?? r.type, r.reg].filter(Boolean).join(" · ") || "—"}{r.country ? <span className="muted"> ({r.country})</span> : null}</td>
      <td>{r.over?.name ?? `${r.lat.toFixed(2)}, ${r.lon.toFixed(2)}`}
        <div className="caption">{r.altitude_m != null ? `${Math.round(r.altitude_m).toLocaleString()} m up` : ""}</div></td>
      <td style={{ minWidth: 220 }}>
        {o ? <>
          <span style={{ color: OUTCOME_COLOUR[o.kind] ?? undefined, fontWeight: LANDED.includes(o.kind) ? 600 : undefined }}>{o.label}</span>{" "}
          <span className="caption" style={{ border: "1px solid var(--line, #ccc)", borderRadius: 3, padding: "0 3px" }}
            title={o.basis === "record" ? "From OpenSky's own record of the flight" : "Worked out here from the positions saved"}>{o.basis === "record" ? "record" : "estimated"}</span>
          {o.how && <div className="caption">{o.how}{o.after_min != null && LANDED.includes(o.kind) ? ` About ${o.after_min} min after the code.` : ""}</div>}
          {o.planned?.to && (o.kind === "returned" || o.kind === "landed") && <div className="caption">Its callsign usually flies {o.planned.from} to {o.planned.to}.</div>}
          {o.record && <div className="caption">{o.record}</div>}
          {o.also && <div className="caption">Positions saved here: {o.also}.</div>}
          {o.cleared && <div className="caption">{o.cleared}.</div>}
        </> : "—"}
      </td>
      <td>
        {r.report && <div><a href={r.report.url} target="_blank" rel="noreferrer">{r.report.title}</a>
          <div className="caption">{r.report.source}, {r.report.match === "likely" ? "likely match" : "possible match"}: {r.report.how.toLowerCase()}.</div></div>}
        {(r.links ?? []).map((l) => <div key={l.href}><a className="small" href={l.href} target="_blank" rel="noreferrer">{l.label === "Aviation Herald" ? "Search Aviation Herald" : l.label}</a></div>)}
      </td>
    </tr>
  );
}
