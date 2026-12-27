"use client";

// The richer map cards for shipping (one ask each, /transport/card/...): a clicked port (the
// Ports, Ports against normal and Every port layers share it), a chokepoint, and the short note
// on the port a clicked ship is heading to. Each part shows only when the app keeps it for that
// place; a line at the foot says what is not kept there. The monthly history chart stays, folded.
import { useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import PlaceHistory from "@/components/PlaceHistory";
import { get, getWithin, type CityDetail, type CityDistances } from "@/lib/api";
import { placeForecast, type PlaceForecast } from "@/lib/weather";
import { compact, dayText } from "@/lib/format";
import { backIn } from "@/lib/pressure";
import { ROUTE_DOMESTIC, ROUTE_INTL } from "@/lib/routes";
import { useRouter } from "next/navigation";
import { eventHref, openEvent } from "@/lib/bigevents";

type Week = { week: string; value: number | null; normal?: number | null };
type Live = {
  id: string; name: string | null; list: boolean; days: number; arrivals: number | null; on_time_pct: number | null; late: number | null;
  stay_median_h: number | null; in_port_now: number | null; due_count: number; due_late: number;
  due: { ship: string | null; at: number | null; late_h: number | null; from: string | null; id: number | null }[];
};
export type PortCardData = {
  kind: "port"; id: string; name: string; entity_id: string | null; lat: number | null; lon: number | null; top?: string | null; km?: number;
  now: { week?: string; value?: number; normal?: number | null; vs_normal?: number | null };
  weeks: Week[]; bands: { week: string; cause: string }[];
  why: { since: string; days: Record<string, number> } | null;
  year: { calls: number | null; import_t: number | null; export_t: number | null } | null;
  mix: { type: string; name: string; share: number }[];
  links: { id: string; name: string; days: number | null; share: number | null }[];
  biggest: { title: string; start: string; worst_pct: number; recover_days: number | null } | null;
  goods: { key: string; measure: "value" | "tonnes"; currency: string | null; from: string; to: string; source: string | null;
    goods: { id: string; name: string; size: number }[]; partners: { id: string; name: string; share: number | null }[] } | null;
  strike: { id: string; name: string; union: string | null; end: string | null; days_to_end: number | null; status: string | null;
    chance: number; level: "low" | "medium" | "high"; call: { id: string; question: string; chance: number | null; due: string } | null } | null;
  limits: { name: string | null; locode: string | null; size: string | null; depth: number | null; max_len: number | null; max_draft: number | null } | null;
  live: Live | null;
};
type ChokeCard = {
  kind: "chokepoint"; id: string; name: string;
  now: { now?: number | null; was?: number | null; change?: number | null; as_of?: string };
  by_kind: { kind: string; name: string; now: number | null; was: number | null; change: number | null }[];
  weeks: Week[]; bands: { start: string; end: string | null; title: string }[];
  biggest: { title: string; start: string; worst_pct: number; recover_days: number | null } | null;
  leans: { id: string; name: string; share: number }[]; leans_year: number | null;
};

const n0 = (v: number | null | undefined) => (typeof v === "number" ? Math.round(v).toLocaleString() : "–");
const pct = (v: number | null | undefined) => (typeof v === "number" ? `${v > 0 ? "+" : ""}${Math.round(v)}%` : "–");
const tone = (v: number | null | undefined) => (typeof v !== "number" || Math.abs(v) < 5 ? "" : v < 0 ? "down" : "up");
const days = (h: number | null | undefined) => (typeof h === "number" ? (h >= 48 ? `${(h / 24).toFixed(1)} d` : `${Math.round(h)} h`) : "–");
const DAY_WORDS: Record<string, string> = { strike: "strike", storm: "storm, quake or flood", wind: "gales", swell: "big swell", rain: "heavy rain", holiday: "public holiday" };
const BAND_COLOUR: Record<string, string> = { strike: "var(--series-7)", storm: "var(--div-neg-3)", weather: "var(--series-4)" };

function Badge({ v, label = "against normal" }: { v: number | null | undefined; label?: string }) {
  if (typeof v !== "number") return null;
  const cls = v <= -10 ? "bad" : v >= 10 ? "good" : "plain";
  return <span className={`mc-badge ${cls}`}>{pct(v)} {label}</span>;
}

// A small weekly line with its normal as a pale band and coloured week bands, drawn at its box's size.
function WeekLine({ weeks, bands = [], spans = [], label }: { weeks: Week[]; bands?: { week: string; cause: string }[];
  spans?: { start: string; end: string | null; title: string }[]; label: string }) {
  const W = 360, H = 70, pad = 3;
  const vals = weeks.map((w) => w.value).filter((v): v is number => typeof v === "number");
  if (vals.length < 3) return null;
  const norms = weeks.map((w) => w.normal).filter((v): v is number => typeof v === "number");
  const lo = Math.min(...vals, ...norms) * 0.9, hi = Math.max(...vals, ...norms) * 1.05 || 1;
  const x = (i: number) => pad + (i / Math.max(1, weeks.length - 1)) * (W - 2 * pad);
  const y = (v: number) => H - pad - ((v - lo) / (hi - lo || 1)) * (H - 2 * pad - 8);
  const idx = new Map(weeks.map((w, i) => [w.week, i]));
  const path = weeks.map((w, i) => (typeof w.value === "number" ? `${i && typeof weeks[i - 1].value === "number" ? "L" : "M"}${x(i).toFixed(1)},${y(w.value).toFixed(1)}` : "")).join("");
  const normal = weeks.map((w, i) => (typeof w.normal === "number" ? `${i ? "L" : "M"}${x(i).toFixed(1)},${y(w.normal).toFixed(1)}` : "")).join("");
  const step = (W - 2 * pad) / Math.max(1, weeks.length - 1);
  const spanX = (s: { start: string; end: string | null }) => {
    const a = weeks.findIndex((w) => w.week >= s.start.slice(0, 10)), e = s.end ? weeks.findIndex((w) => w.week > s.end!.slice(0, 10)) : -1;
    const i0 = a < 0 ? 0 : Math.max(0, a - 1), i1 = e < 0 ? (s.end ? weeks.length - 1 : i0 + 1) : e;
    return [x(i0), Math.max(step, x(i1) - x(i0))];
  };
  const last = weeks.length - 1;
  return (
    <svg className="mc-chart" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={label}>
      {bands.map((b) => { const i = idx.get(b.week); return i === undefined ? null
        : <rect key={b.week} x={x(i) - step / 2} y={0} width={step} height={H} fill={BAND_COLOUR[b.cause] ?? "var(--muted)"} opacity={0.22}><title>{dayText(b.week)}: {b.cause}</title></rect>; })}
      {spans.map((s) => { const [a, w] = spanX(s); return <rect key={s.start + s.title} x={a} y={0} width={w} height={H} fill="var(--div-neg-3)" opacity={0.15}><title>{s.title}</title></rect>; })}
      {normal && <path d={normal} fill="none" stroke="var(--muted)" strokeWidth={1} strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />}
      <path d={path} fill="none" stroke="var(--series-1)" strokeWidth={1.7} vectorEffect="non-scaling-stroke" />
      {typeof weeks[last]?.value === "number" && <circle cx={x(last)} cy={y(weeks[last].value!)} r={2.5} fill="var(--series-1)" />}
    </svg>
  );
}

function Fold({ title, side, children, open = false }: { title: string; side?: string; children: React.ReactNode; open?: boolean }) {
  return (
    <details className="mc-sec" open={open}>
      <summary><b>{title}</b>{side && <span className="muted">{side}</span>}</summary>
      {children}
    </details>
  );
}

function money(v: number, cur: string | null) {
  return `${cur ? `${cur} ` : ""}${compact(v)}`;
}

function useCard<T>(path: string | null, params: Record<string, string | number | undefined> = {}) {
  const [got, setGot] = useState<{ key: string; data: T | null; error?: string } | null>(null);
  const key = path ? `${path}?${JSON.stringify(params)}` : "";
  useEffect(() => {
    if (!path) return;
    let live = true;
    // given up after a while, so a busy server shows as an error rather than "Gathering…" for ever
    getWithin<T | null>(path, params, 45_000).then((d) => live && setGot({ key, data: d }))
      .catch((e) => live && setGot({ key, data: null, error: String(e?.message ?? e) }));
    return () => { live = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return got && got.key === key ? got : null;
}

// A clicked port. Ports and Ports against normal carry a PortWatch id; an Every port dot is matched
// to the PortWatch port within 8 km (its own harbour figures still show when none is).
export function PortCard({ layer, p, at }: { layer: string; p: Record<string, unknown>; at: { lng: number; lat: number } }) {
  const id = layer === "ports_all" ? null : typeof p.id === "string" && p.id ? p.id : null;
  const got = useCard<PortCardData>(id ? `/transport/card/port/${encodeURIComponent(id)}` : "/transport/card/near", id ? {} : { lat: at.lat, lon: at.lng });
  if (!got) return <p className="small muted">Gathering what is kept about this port…</p>;
  if (got.error) return <p className="small error">Could not ask the server about this port: {got.error}</p>;
  const c = got.data;
  if (!c) {
    return (
      <div className="mc">
        <p className="small muted">No IMF PortWatch port within 8 km, so no weekly ship figures for this one.</p>
        <PlaceHistory layer={layer} p={p} at={at} />
      </div>
    );
  }
  return <PortBody c={c} layer={layer} p={p} at={at} />;
}

function PortBody({ c, layer, p, at }: { c: PortCardData; layer: string; p: Record<string, unknown>; at: { lng: number; lat: number } }) {
  const lv = c.live;
  const missing: string[] = [];
  if (!lv) missing.push("ships due and on-time (the app reads this port's list or follows its ships only for some ports)");
  if (!c.goods) missing.push("goods (kept for NZ, EU, UK, US and Australian ports)");
  const tonnes = c.year ? (c.year.import_t ?? 0) + (c.year.export_t ?? 0) : null;
  const why = c.why ? Object.entries(c.why.days).map(([k, n]) => `${DAY_WORDS[k] ?? k} ${n} day${n === 1 ? "" : "s"}`) : [];
  const gmax = Math.max(1, ...(c.goods?.goods ?? []).map((g) => g.size));
  return (
    <div className="mc">
      <div className="mc-head">
        <span className="muted small">Port{c.entity_id ? `, ${c.entity_id}` : ""}{c.km != null ? ` (PortWatch port ${c.km} km away)` : ""}</span>
        <Badge v={c.now.vs_normal} />
      </div>
      <div className="mc-tiles">
        {typeof c.now.value === "number" && <div><b>{n0(c.now.value)}<small>/wk</small></b><span>ships last week{typeof c.now.normal === "number" ? `, usually ${n0(c.now.normal)}` : ""}</span></div>}
        {lv?.stay_median_h != null && <div><b>{days(lv.stay_median_h)}</b><span>median time in port, {lv.days} days</span></div>}
        {lv?.on_time_pct != null && <div><b>{lv.on_time_pct}%</b><span>arrived on time ({lv.arrivals} arrivals)</span></div>}
        {tonnes ? <div><b>{compact(tonnes)} t</b><span>cargo, last 12 months</span></div>
          : c.year?.calls ? <div><b>{n0(c.year.calls)}</b><span>ship calls, last 12 months</span></div> : null}
      </div>
      {c.weeks.length > 2 && (
        <>
          <WeekLine weeks={c.weeks} bands={c.bands} label={`${c.name}: ships a week against normal`} />
          <div className="mc-cap"><span>Ships a week, last {c.weeks.length} weeks; dashed: normal</span>
            {c.bands.length > 0 && <span><i style={{ background: BAND_COLOUR.strike }} />strike <i style={{ background: BAND_COLOUR.storm }} />storm <i style={{ background: BAND_COLOUR.weather }} />weather</span>}</div>
        </>
      )}
      {why.length > 0 && <p className="small" style={{ margin: "3px 0" }}><b>Going on lately:</b> {why.join(", ")} in the last four weeks.</p>}
      {c.mix.length > 0 && <p className="small muted" style={{ margin: "2px 0" }}>Ships: {c.mix.slice().sort((a, b) => b.share - a.share).slice(0, 3).map((m) => `${m.name.toLowerCase()} ${Math.round(m.share)}%`).join(", ")}</p>}

      {c.goods && c.goods.goods.length > 0 && (
        <Fold title="Goods through it" side={`${c.goods.from.slice(0, 7)} to ${c.goods.to.slice(0, 7)}, by ${c.goods.measure}`} open>
          <div className="mc-bars">
            {c.goods.goods.map((g) => (
              <div key={g.id} className="row"><span>{g.name}</span><i style={{ width: `${(100 * g.size) / gmax}%` }} />
                <b>{c.goods!.measure === "value" ? money(g.size, c.goods!.currency) : `${compact(g.size)} t`}</b></div>))}
          </div>
          {c.goods.partners.length > 0 && <p className="small muted" style={{ margin: "2px 0" }}>Mostly with {c.goods.partners.map((x) => `${x.name}${x.share != null ? ` ${Math.round(x.share)}%` : ""}`).join(", ")}</p>}
        </Fold>
      )}
      {lv && lv.due_count > 0 && (
        <Fold title="Ships due, next 48 hours" side={`${lv.due_count} due${lv.due_late ? `, ${lv.due_late} running late` : ""}`}>
          <table className="mc-rows"><tbody>{lv.due.map((d, i) => (
            <tr key={`${d.ship}${i}`}><td>{d.ship ?? "?"}</td>
              <td className="n">{d.at ? new Date(d.at * 1000).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "–"}</td>
              <td className={`n ${(d.late_h ?? 0) > 2 ? "down" : ""}`}>{typeof d.late_h === "number" ? (d.late_h > 2 ? `+${Math.round(d.late_h)} h` : "on time") : ""}</td>
              <td className="muted">{d.from ? `from ${dayText(d.from)}` : ""}</td></tr>))}</tbody></table>
        </Fold>
      )}
      {c.strike && (
        <Fold title="Strike watch" side={c.strike.union ?? c.strike.name} open={c.strike.level !== "low"}>
          <p className="small" style={{ margin: "2px 0" }}>{c.strike.status ?? "Agreement"}{c.strike.end ? `, ends ${dayText(c.strike.end)}` : ", end date not known"}.
            {" "}Rule-of-thumb chance of a strike before then: <span className={`mc-badge ${c.strike.level === "low" ? "plain" : "bad"}`}>{c.strike.level}, {Math.round(c.strike.chance * 100)}%</span></p>
          {c.strike.call && <p className="mc-call small"><b>{c.strike.call.chance != null ? `${Math.round(c.strike.call.chance * 100)}%` : "?"}</b>
            <span>Logged call: {c.strike.call.question} Due {dayText(c.strike.call.due)}.</span></p>}
        </Fold>
      )}
      {c.links.length > 0 && (
        <Fold title={`Where ${c.name}'s ships go next`} side="share of its capacity">
          <p className="small" style={{ margin: "2px 0" }}>{c.links.map((l) => `${l.name}${l.share != null ? ` ${l.share}%` : ""}${l.days != null ? ` (${l.days} days)` : ""}`).join(", ")}</p>
        </Fold>
      )}
      {c.biggest && <p className="small" style={{ margin: "3px 0" }}><b>Biggest hit kept:</b> {c.biggest.title}, {dayText(c.biggest.start.slice(0, 7))}: <span className="down">{pct(c.biggest.worst_pct)}</span> at worst; back in: {backIn({ start_date: c.biggest.start, recover_days: c.biggest.recover_days ?? null })}</p>}
      {c.limits && (c.limits.max_len || c.limits.max_draft || c.limits.depth) && (
        <p className="small muted" style={{ margin: "2px 0" }}>Biggest ship it takes: {[c.limits.max_len && `${n0(c.limits.max_len)} m long`, c.limits.max_draft && `${c.limits.max_draft} m draught`].filter(Boolean).join(", ") || "not listed"}
          {c.limits.depth ? `; channel ${c.limits.depth} m` : ""} (World Port Index)</p>)}
      <Fold title="Longer history" side="monthly, since 2019"><PlaceHistory layer={layer} p={p} at={at} /></Fold>
      {missing.length > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>Not kept for this port: {missing.join("; ")}.</p>}
      <div className="mc-links small">
        <a href={`/transport?tab=pressure&place=port:${encodeURIComponent(c.id)}`}>Port pressure</a>
        {lv && <a href={`/live?tab=ports&port=${encodeURIComponent(lv.id)}`}>Ports tab</a>}
        {c.goods && <a href={`/transport?tab=goods&port=${encodeURIComponent(c.goods.key)}`}>Goods by port</a>}
        {c.strike && <a href="/transport?tab=strikes">Strike watch</a>}
        {c.entity_id && <a href={`/layers/ports?country=${encodeURIComponent(c.entity_id)}`}>All ports in {c.entity_id}</a>}
        <AskButton title={`${c.name} (port)`} entity={c.entity_id ?? undefined} parts={() => [{ key: "port", kind: "data", label: `${c.name} port card`, text: portText(c) }]} />
      </div>
    </div>
  );
}

function portText(c: PortCardData): string {
  const out = [`${c.name}${c.entity_id ? ` (${c.entity_id})` : ""}`];
  if (typeof c.now.value === "number") out.push(`Ships last week ${c.now.value}, normal ${c.now.normal ?? "?"}, last four weeks ${pct(c.now.vs_normal)} against normal`);
  if (c.live) out.push(`Arrived on time ${c.live.on_time_pct ?? "?"}% of ${c.live.arrivals ?? 0}; median time in port ${days(c.live.stay_median_h)}; ${c.live.due_count} ships due in 48 hours`);
  if (c.goods) out.push(`Goods: ${c.goods.goods.map((g) => `${g.name} ${compact(g.size)}`).join(", ")}`);
  if (c.strike) out.push(`Strike watch: ${c.strike.name}, ends ${dayText(c.strike.end) || "?"}, chance ${Math.round(c.strike.chance * 100)}%`);
  if (c.biggest) out.push(`Biggest hit: ${c.biggest.title} ${dayText(c.biggest.start)} ${c.biggest.worst_pct}%`);
  return out.join("\n");
}

// A clicked chokepoint: ships a day against a year before, by kind, and who leans on it.
export function ChokepointCard({ id, name, onCountries }: { id: string; name: string; onCountries?: (c: { id: string; name: string }[]) => void }) {
  const got = useCard<ChokeCard>(`/transport/card/chokepoint/${encodeURIComponent(id)}`, { name });
  const c = got?.data;
  useEffect(() => { if (c && onCountries) onCountries(c.leans.map((l) => ({ id: l.id, name: l.name }))); }, [c]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!got) return <p className="small muted">Gathering what is kept about this chokepoint…</p>;
  if (!c) return <p className="small error">Could not ask the server about it{got.error ? `: ${got.error}` : ""}.</p>;
  const n = c.now;
  return (
    <div className="mc">
      <div className="mc-head"><span className="muted small">{n.as_of ? `30 days to ${dayText(n.as_of)}, against the same days a year before` : "No daily figures stored yet"}</span>
        <Badge v={n.change} label="on a year before" /></div>
      {n.now != null && (
        <div className="mc-tiles">
          <div><b>{n.now.toFixed(n.now < 10 ? 1 : 0)}</b><span>ships a day</span></div>
          {n.was != null && <div><b>{n.was.toFixed(n.was < 10 ? 1 : 0)}</b><span>a year before</span></div>}
          {c.by_kind.find((k) => k.kind === "capacity")?.now != null && (
            <div><b>{compact(c.by_kind.find((k) => k.kind === "capacity")!.now!)} t</b><span>cargo a day, <span className={tone(c.by_kind.find((k) => k.kind === "capacity")!.change)}>{pct(c.by_kind.find((k) => k.kind === "capacity")!.change)}</span></span></div>)}
        </div>
      )}
      {c.weeks.length > 2 && (<><WeekLine weeks={c.weeks} spans={c.bands} label={`${c.name}: ships a day, by week`} />
        <div className="mc-cap"><span>Ships a day, week by week</span>{c.bands.length > 0 && <span><i style={{ background: "var(--div-neg-3)" }} />kept disruptions</span>}</div></>)}
      {c.by_kind.filter((k) => k.kind !== "capacity").length > 0 && (
        <table className="mc-rows"><thead><tr><th>Kind</th><th className="n">Now</th><th className="n">Year before</th><th className="n">Change</th></tr></thead>
          <tbody>{c.by_kind.filter((k) => k.kind !== "capacity").map((k) => (
            <tr key={k.kind}><td>{k.name}</td><td className="n">{k.now?.toFixed(1) ?? "–"}</td><td className="n muted">{k.was?.toFixed(1) ?? "–"}</td>
              <td className={`n ${tone(k.change)}`}>{pct(k.change)}</td></tr>))}</tbody></table>
      )}
      {c.biggest && <p className="small" style={{ margin: "4px 0" }}><b>Biggest hit kept:</b> {c.biggest.title}, {dayText(c.biggest.start.slice(0, 7))}: <span className="down">{pct(c.biggest.worst_pct)}</span> at worst; back in: {backIn({ start_date: c.biggest.start, recover_days: c.biggest.recover_days ?? null })}</p>}
      {c.leans.length > 0 && <p className="small" style={{ margin: "4px 0" }}><b>Leans on it most</b> (share of goods trade through it{c.leans_year ? `, ${c.leans_year}` : ""}; outlined): {c.leans.map((l) => `${l.name} ${Math.round(l.share)}%`).join(", ")}</p>}
      <div className="mc-links small">
        <a href={`/transport?tab=pressure&place=chokepoint:${encodeURIComponent(c.id)}`}>Port pressure</a>
        <a href={`/transport?tab=whatif&kind=chokepoint&id=${encodeURIComponent(name)}`}>What if it closed?</a>
        <AskButton title={name} parts={() => [{ key: "choke", kind: "data", label: `${name} card`,
          text: [`${name}: ${n.now ?? "?"} ships a day, ${pct(n.change)} on a year before`, ...c.by_kind.map((k) => `${k.name} ${k.now} (${pct(k.change)})`),
            c.leans.length ? `Leans on it: ${c.leans.map((l) => `${l.name} ${l.share}%`).join(", ")}` : ""].filter(Boolean).join("\n") }]} />
      </div>
    </div>
  );
}

// Under a clicked ship: the port it is heading to, in a few lines (its card's against-normal, causes,
// strike watch and time in port), with how this ship fared there before when it was followed.
export function NextPortNote({ lat, lon, name, shipId }: { lat: number; lon: number; name: string | null; shipId?: string }) {
  const got = useCard<PortCardData>("/transport/card/near", { lat, lon, km: 15 });
  const c = got?.data;
  if (!c) return null;
  const lv = c.live;
  const why = c.why ? Object.entries(c.why.days).map(([k, n]) => `${DAY_WORDS[k] ?? k} ${n} day${n === 1 ? "" : "s"}`) : [];
  const mine = shipId && lv ? lv.due.find((d) => d.id != null && String(d.id) === shipId) : undefined;
  return (
    <div className="mc-sec mc-next small">
      <div><b>{name || c.name} now</b> <Badge v={c.now.vs_normal} /></div>
      <p style={{ margin: "2px 0" }}>
        {[lv?.stay_median_h != null ? `Ships stay about ${days(lv.stay_median_h)} in port` : null,
          lv?.on_time_pct != null ? `${lv.on_time_pct}% arrive on time` : null,
          why.length ? `${why.join(", ")} in the last four weeks` : null,
          c.strike ? `strike watch ${c.strike.level}${c.strike.end ? ` (agreement ends ${dayText(c.strike.end)})` : ""}` : null].filter(Boolean).join("; ") || "Nothing unusual kept"}.
        {mine && typeof mine.late_h === "number" ? ` Its own list has this ship ${mine.late_h > 2 ? `${Math.round(mine.late_h)} h late` : "on time"}.` : ""}
      </p>
      <a href={`/transport?tab=pressure&place=port:${encodeURIComponent(c.id)}`}>{c.name}: port pressure</a>
      {lv && <> · <a href={`/live?tab=ports&port=${encodeURIComponent(lv.id)}`}>Ports tab</a></>}
    </div>
  );
}

// ---------------------------------------------------------------------------------------------
// Airports, cities and planes.

type RouteDest = { icao: string; iata: string | null; name: string; country: string | null; per_day: number; intl?: boolean | null };
type AirportCardData = {
  codes: string[];
  busy: { icao: string; per_day: number | null; peak_hour: number | null; peak_flights: number | null; record_hour: number | null;
    hourly_limit: number | null; annual_limit?: number | null; slot_level?: number | string | null; use: number | null; against: "limit" | "record" | null;
    curfew: string | null; gates?: number | null; stands?: number | null; days: number;
    hours?: (number | null)[]; weekend_hours?: (number | null)[]; curfew_hours?: number[] } | null;
  routes: { days: number; departures_per_day: number; arrivals_per_day: number;
    destinations: RouteDest[]; domestic?: RouteDest[]; international?: RouteDest[];
    domestic_per_day?: number; international_per_day?: number; domestic_routes?: number; international_routes?: number; long?: number;
    airlines?: { code: string; name: string; per_day: number; share: number }[];
    weekly?: { from: string; to: string; per_day: number; complete: boolean }[] } | null;
  delays?: { europe?: { month: string; flights_a_day?: number; arr_delay_min?: number | null; taxi_add_min?: number | null; asma_add_min?: number | null };
    faa?: { now: { kind: string; reason: string; detail: string }[]; error?: string } } | null;
  years: { year: number; passengers: number | null; freight_t: number | null }[];
  lateness: { arrivals: number; arrive_avg_min: number | null; arrive_30: number; departures: number; leave_avg_min: number | null; leave_30: number } | null;
  skill: { city: string; best_name: string; temp: number | null; n: number } | null;
  timetable?: { services: number; high: number; medium: number; arrivals?: number; seats_per_day: number | null; covered_days: number; first: string | null; last: string | null } | null;
};

function Bars({ rows, colour = "var(--series-1)" }: { rows: { key: string; label: string; v: number; text: string }[]; colour?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.v));
  return (
    <div className="mc-bars">{rows.map((r) => (
      <div key={r.key} className="row"><span title={r.label}>{r.label}</span><i style={{ width: `${(100 * r.v) / max}%`, background: colour }} /><b>{r.text}</b></div>))}
    </div>
  );
}

function YearBars({ years, label }: { years: { year: number; v: number }[]; label: string }) {
  const max = Math.max(1, ...years.map((y) => y.v));
  return (
    <div className="mc-years" role="img" aria-label={label}>
      {years.map((y) => (
        <div key={y.year}><b>{compact(y.v)}</b><i style={{ height: `${Math.max(3, (100 * y.v) / max)}%` }} /><span>{String(y.year).slice(2)}</span></div>))}
    </div>
  );
}

function Tomorrow({ lat, lon, skill }: { lat: number; lon: number; skill?: { best_name: string; city: string } | null }) {
  const [f, setF] = useState<PlaceForecast | null>(null);
  useEffect(() => { let live = true; placeForecast(lat, lon).then((d) => live && setF(d)).catch(() => {}); return () => { live = false; }; }, [lat, lon]);
  const d = f?.daily?.[1];
  if (!f || f.error || !d) return null;
  return (
    <p className="small" style={{ margin: "3px 0" }}><b>Tomorrow:</b> {d.high != null ? `${Math.round(d.high)}°` : ""}{d.low != null ? ` / ${Math.round(d.low)}°` : ""}
      {d.words ? `, ${d.words.toLowerCase()}` : ""}{d.wind != null ? `, wind ${Math.round(d.wind)} km/h` : ""}
      {skill ? <span className="muted"> · most right near {skill.city} lately: {skill.best_name}</span> : null}</p>
  );
}

// Flights each local hour on a weekday (busy hours, last 4 weeks): curfew hours shaded, the limit as a line.
function HourStrip({ hours, curfew, limit, peak }: { hours: (number | null)[]; curfew?: number[]; limit?: number | null; peak?: number | null }) {
  const top = Math.max(1, limit ?? 0, ...hours.map((h) => h ?? 0));
  const off = new Set(curfew ?? []);
  return (
    <div role="img" aria-label="Flights each hour of a weekday" style={{ margin: "4px 0 0" }}>
      <div style={{ position: "relative", display: "flex", alignItems: "flex-end", gap: 1, height: 46 }}>
        {limit ? <div title={`Limit ${limit} an hour`} style={{ position: "absolute", left: 0, right: 0, bottom: `${(100 * limit) / top}%`, borderTop: "1px dashed var(--bad, #c33)" }} /> : null}
        {hours.map((h, i) => (
          <div key={i} title={`${String(i).padStart(2, "0")}:00 · ${h ?? 0} flights`} style={{ flex: "1 1 0", height: "100%", display: "flex", alignItems: "flex-end",
            background: off.has(i) ? "color-mix(in srgb, var(--muted) 18%, transparent)" : undefined }}>
            <i style={{ display: "block", width: "100%", height: `${Math.max(2, (100 * (h ?? 0)) / top)}%`, borderRadius: "2px 2px 0 0",
              background: i === peak ? "var(--ink)" : "var(--place-airport)" }} />
          </div>))}
      </div>
      <div className="muted" style={{ display: "flex", justifyContent: "space-between", fontSize: 10 }}><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>
    </div>
  );
}

// Flights a day, week by week (from the daily lists of every flight).
function WeekBars({ weeks }: { weeks: { from: string; per_day: number; complete: boolean }[] }) {
  const top = Math.max(1, ...weeks.map((w) => w.per_day));
  return (
    <div className="mc-years" role="img" aria-label="Flights a day, week by week" style={{ height: 60 }}>
      {weeks.map((w) => (
        <div key={w.from} title={`Week from ${w.from}: ${w.per_day} take-offs and landings a day${w.complete ? "" : " (not all filled in yet: reads low)"}`}>
          <b>{Math.round(w.per_day)}</b><i style={{ height: `${Math.max(3, (100 * w.per_day) / top)}%`, opacity: w.complete ? 1 : 0.45 }} />
          <span>{w.from.slice(8)}/{w.from.slice(5, 7)}</span></div>))}
    </div>
  );
}

// Every flight that left or landed on one day, in time order: shut until clicked, and asked for only then.
type AirportDay = { day: string | null; days: string[]; tz: string | null; departures: number; arrivals: number; complete: boolean;
  flights: { time: number; kind: "departure" | "arrival"; callsign: string | null; airline: string | null; plane: string; other: string | null;
    other_name: string | null; other_iata: string | null; intl: boolean | null }[] };
function AirportDayList({ code }: { code: string }) {
  const [open, setOpen] = useState(false);
  const [day, setDay] = useState<string | null>(null);
  const [d, setD] = useState<AirportDay | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    let live = true;
    setErr(null);
    get<AirportDay>(`/routes/airport/${encodeURIComponent(code)}/day`, { day: day ?? undefined })
      .then((x) => live && setD(x)).catch((e) => live && setErr(String(e?.message ?? e)));
    return () => { live = false; };
  }, [open, day, code]);
  const tz = d?.tz ?? undefined;
  const t = (s: number) => new Date(s * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: tz });
  return (
    <details className="mc-sec" onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
      <summary><b>Every flight on a day</b><span className="muted">click to show</span></summary>
      {!open ? null : err ? <p className="small error">{err}</p> : !d ? <p className="small muted">Reading the day&apos;s list…</p> : (
        <>
          <div className="small" style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", margin: "3px 0" }}>
            <select value={d.day ?? ""} onChange={(e) => setDay(e.target.value)} aria-label="Day (UTC)">
              {d.days.map((x) => <option key={x} value={x}>{x}</option>)}</select>
            <span className="muted">{d.departures} take-offs, {d.arrivals} landings · times {tz ? `local (${tz.split("/").pop()?.replace("_", " ")})` : "in your time zone"} · UTC day</span>
          </div>
          {!d.complete && <p className="caption" style={{ margin: "0 0 3px" }}>This day is not fully filled in yet: some flights may be missing.</p>}
          {!d.flights.length ? <p className="small muted">No flights here on this day.</p> : (
            <div style={{ maxHeight: 260, overflowY: "auto" }}>
              <table className="small">
                <thead><tr><th>Time</th><th></th><th>Flight</th><th>From / to</th><th>Plane</th></tr></thead>
                <tbody>{d.flights.map((f) => (
                  <tr key={`${f.plane}${f.time}${f.kind}`}>
                    <td style={{ whiteSpace: "nowrap" }}>{t(f.time)}</td><td style={{ whiteSpace: "nowrap" }} title={f.kind === "departure" ? "Took off" : "Landed"}>{f.kind === "departure" ? "↑ out" : "↓ in"}</td>
                    <td title={f.airline ?? undefined}>{f.callsign ?? <span className="muted">no callsign</span>}</td>
                    <td style={{ color: f.intl ? ROUTE_INTL : undefined }}>{f.other_name ? `${f.kind === "departure" ? "to" : "from"} ${f.other_name}` : <span className="muted">not known</span>}</td>
                    <td className="muted" title="The plane's transponder code: the same code twice is one plane flying twice">{f.plane}</td>
                  </tr>))}</tbody>
              </table>
            </div>)}
        </>)}
    </details>
  );
}

// A timetable worked out from flights seen (not a published one): shut until clicked, and asked for only then.
type Service = { callsign: string; flight: string; airline: string | null; cargo: boolean; other: string | null; other_name: string | null;
  other_iata: string | null; intl: boolean | null; time: string; spread_min: number; days: boolean[]; irregular: boolean; per_week: number;
  seen: number; expected: number; regularity: number; first: string; last: string; status: "new" | "not seen lately" | null;
  type: string | null; seats: number | null; duration_min: number | null; confidence: "high" | "medium" | "low" };
type Timetable = { icao: string; tz: string; direction: "out" | "in"; learned: boolean; days: number; asked_days: number; covered_days: number;
  first: string | null; last: string | null; once: number; services: Service[]; learning_since: string | null; note: string | null;
  summary: { services: number; high: number; medium: number; seats_per_day: number | null } };
const SURE: Record<Service["confidence"], { dots: string; word: string }> = {
  high: { dots: "●●●", word: "sure" }, medium: { dots: "●●○", word: "fairly sure" }, low: { dots: "●○○", word: "unsure" } };
const WEEK = ["M", "T", "W", "T", "F", "S", "S"];
const WEEK_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
function AirportTimetable({ code, known }: { code: string; known?: AirportCardData["timetable"] }) {
  const [open, setOpen] = useState(false);
  const [dir, setDir] = useState<"out" | "in">("out");
  const [all, setAll] = useState(false);
  const [d, setD] = useState<Timetable | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    let live = true;
    setErr(null);
    get<Timetable>(`/routes/airport/${encodeURIComponent(code)}/timetable`, { dir })
      .then((x) => live && setD(x)).catch((e) => live && setErr(String(e?.message ?? e)));
    return () => { live = false; };
  }, [open, dir, code]);
  const shown = (d?.services ?? []).filter((x) => all || x.confidence !== "low");
  const hidden = (d?.services.length ?? 0) - shown.length;
  const side = known ? `${known.services} regular flights leaving worked out (${known.high} sure), from ${known.covered_days} days seen` : "click to work out from flights seen";
  const zone = d?.tz ? d.tz.split("/").pop()?.replace("_", " ") : null;
  return (
    <details className="mc-sec" onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
      <summary><b>Worked-out timetable</b><span className="muted">{side}</span></summary>
      {!open ? null : err ? <p className="small error">{err}</p> : !d ? <p className="small muted">Working it out from the flights seen…</p> : (
        <>
          <div className="small" style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap", margin: "3px 0" }}>
            <span role="group" aria-label="Leaving or landing" style={{ display: "inline-flex", gap: 2 }}>
              {(["out", "in"] as const).map((k) => (
                <button key={k} type="button" className={`chip${dir === k ? "" : " off"}`} aria-pressed={dir === k} style={{ fontWeight: dir === k ? 700 : 400 }} onClick={() => setDir(k)}>
                  {k === "out" ? "Leaving" : "Landing"}</button>))}
            </span>
            <label><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> unsure ones too</label>
            <span className="muted">{d.summary.services} worked out · {d.summary.high} sure · times local{zone ? ` (${zone})` : ""}</span>
          </div>
          {d.summary.seats_per_day ? <p className="small" style={{ margin: "2px 0" }}>About <b>{n0(d.summary.seats_per_day)}</b> seats a day {dir === "out" ? "leaving" : "landing"} on the sure and fairly sure services (rough: usual seats for each plane type; freight flights left out).</p> : null}
          {!shown.length ? <p className="small muted">{d.note ?? (hidden ? `Only unsure ones so far (${hidden}): tick "unsure ones too".` : "Nothing worked out yet.")}</p> : (
            <div style={{ maxHeight: 300, overflowY: "auto" }}>
              <table className="small">
                <thead><tr><th>Time</th><th>Flight</th><th>{dir === "out" ? "To" : "From"}</th><th>Days</th><th title="How sure: days seen, how much the time wanders, how often it was seen of the days it should have been">Sure</th></tr></thead>
                <tbody>{shown.map((x) => (
                  <tr key={x.callsign} style={{ opacity: x.confidence === "low" ? 0.6 : 1 }}>
                    <td style={{ whiteSpace: "nowrap" }} title={x.spread_min ? `Usually within ${x.spread_min} min of this` : "The same minute each time"}>{x.time}{x.spread_min > 15 ? <span className="muted"> ±{x.spread_min}</span> : null}</td>
                    <td style={{ whiteSpace: "nowrap" }} title={`${x.airline ?? ""} · callsign ${x.callsign}${x.cargo ? " · freight" : ""}`}>{x.flight}{x.cargo ? <span className="muted"> freight</span> : null}
                      {x.status && <span className={x.status === "new" ? "up" : "down"} style={{ fontSize: 11.5 }}> {x.status}</span>}
                      <div className="muted" style={{ fontSize: 11.5 }} title="Usual plane type, and its usual seats (rough)">{x.type ?? "plane ?"}{x.seats ? ` · ~${x.seats} seats` : ""}</div></td>
                    <td style={{ color: x.intl ? ROUTE_INTL : undefined }} title={x.duration_min ? `About ${Math.floor(x.duration_min / 60)} h ${x.duration_min % 60} min in the air` : undefined}>{x.other_name ?? <span className="muted">not known</span>}</td>
                    <td style={{ whiteSpace: "nowrap", fontFamily: "var(--mono, monospace)" }}
                      title={x.irregular ? `No set weekdays: about ${x.per_week} a week` : `Flies on ${x.days.map((on, i) => on ? WEEK_NAMES[i] : null).filter(Boolean).join(", ")}`}>
                      {x.irregular ? <span className="muted">~{x.per_week}/wk</span> : x.days.map((on, i) => <span key={i} style={{ opacity: on ? 1 : 0.25, fontWeight: on ? 700 : 400 }}>{WEEK[i]}</span>)}</td>
                    <td style={{ whiteSpace: "nowrap" }} title={`${SURE[x.confidence].word}: seen on ${x.seen} of the ${x.expected} days it should have been, first ${dayText(x.first)}, last ${dayText(x.last)}`}>
                      <span aria-label={SURE[x.confidence].word}>{SURE[x.confidence].dots}</span></td>
                  </tr>))}</tbody>
              </table>
            </div>)}
          <p className="caption" style={{ margin: "3px 0 0" }}>Worked out from flights seen, not a published timetable: a flight number seen at about the same time on two or more days.
            Times are when the plane was first seen in the air (leaving) or last seen (landing); where receivers are few they read late, and some flights are never seen.
            {d.covered_days ? ` Flights seen here on ${d.covered_days} days, ${dayText(d.first)} to ${dayText(d.last)}.` : ""}{d.once ? ` ${d.once} flight numbers seen only once are left out.` : ""}
            {d.learned ? ` Learning this airport${d.learning_since ? ` since ${d.learning_since}` : ""}${d.asked_days ? `, ${d.asked_days} of its days asked directly` : ""}: it grows as days come in.` : " From the saved days of every flight (the last four weeks)."}</p>
        </>)}
    </details>
  );
}

// A clicked airport: its busy hours, where its flights go, passengers each year, lateness and tomorrow's weather.
export function AirportCard({ p, at }: { p: Record<string, unknown>; at: { lng: number; lat: number } }) {
  const codes = [p.icao, p.iata, p.ident].filter((c): c is string => typeof c === "string" && !!c.trim());
  const got = useCard<AirportCardData>(codes.length ? "/transport/card/airport" : null, { code: codes.join(","), lat: at.lat, lon: at.lng });
  if (!codes.length) return <p className="small muted">This airport has no code to look its figures up by.</p>;
  if (!got) return <p className="small muted">Gathering what is kept about this airport…</p>;
  const c = got.data;
  if (!c) return <p className="small error">Could not ask the server about this airport{got.error ? `: ${got.error}` : ""}.</p>;
  const b = c.busy, r = c.routes, ys = c.years.filter((y) => typeof y.passengers === "number") as { year: number; passengers: number }[];
  const last = ys[ys.length - 1], prev = ys[ys.length - 2];
  // Take-offs plus landings a day: from the routes flown over the last 7 days when kept (the fullest count),
  // else the busy-hours count over 4 weeks. Every figure on the card counts both, so they add up.
  const perDay = r ? r.departures_per_day + r.arrivals_per_day : b?.per_day ?? null;
  const wk = r?.weekly ?? [];
  const weekChange = wk.length >= 5 && wk[wk.length - 5].per_day > 0 && wk[wk.length - 1].complete === wk[wk.length - 5].complete
    ? 100 * (wk[wk.length - 1].per_day / (wk.slice(-5, -1).reduce((t, w) => t + w.per_day, 0) / 4) - 1) : null;
  const name = String(p.name ?? codes[0]);
  const missing: string[] = [];
  if (!b) missing.push("busy hours (only airports on the busy-hours list)");
  if (!r) missing.push("routes (Routes flown has no flights counted here)");
  if (!ys.length) missing.push("passengers each year");
  return (
    <div className="mc">
      <div className="mc-head"><span className="muted small">{codes.join(" · ")}{p.city ? `, ${String(p.city)}` : ""}</span>
        {b?.use != null && <span className={`mc-badge ${b.use >= 90 ? "bad" : "plain"}`}>busiest hour {b.use}% of its {b.against === "limit" ? "limit" : "record"}</span>}</div>
      <div className="mc-tiles">
        {perDay != null && <div><b>{n0(perDay)}</b><span>take-offs and landings a day{r ? ` (${n0(r.departures_per_day)} leaving), last ${r.days} days` : ", last 4 weeks"}
          {weekChange != null && <>, <span className={tone(weekChange)}>{pct(weekChange)}</span> on 4 weeks before</>}</span></div>}
        {r?.international_per_day != null && r.domestic_per_day != null && (r.international_per_day + r.domestic_per_day) > 0 && (
          <div><b style={{ color: ROUTE_INTL }}>{Math.round((100 * r.international_per_day) / (r.international_per_day + r.domestic_per_day))}%</b>
            <span>international ({n0(r.international_per_day)} take-offs and landings a day, {r.international_routes ?? 0} routes)</span></div>)}
        {b?.peak_flights != null && <div><b>{n0(b.peak_flights)}</b><span>take-offs and landings at its busiest hour{b.peak_hour != null ? `, ${String(b.peak_hour).padStart(2, "0")}:00` : ""}</span></div>}
        {last && <div><b>{compact(last.passengers)}</b><span>passengers {last.year}{prev && prev.passengers ? <>, <span className={tone(100 * (last.passengers / prev.passengers - 1))}>{pct(100 * (last.passengers / prev.passengers - 1))}</span></> : null}</span></div>}
        {b && <div><b>{b.curfew ? "Yes" : "None"}</b><span>{b.curfew ? `curfew ${b.curfew}` : "curfew"}</span></div>}
        {b && (b.gates || b.stands) ? <div><b>{n0(b.gates ?? null)}{b.stands ? <small>/ {n0(b.stands)}</small> : null}</b><span>gates / stands (OpenStreetMap)</span></div> : null}
      </div>
      {b?.hours && b.hours.some((h) => (h ?? 0) > 0) && (
        <Fold title="Busy hours" side={`take-offs and landings each hour, weekdays, last 4 weeks, local time${b.hourly_limit ? `, limit ${b.hourly_limit} an hour` : b.record_hour ? `, record ${b.record_hour} an hour` : ""}`} open>
          <HourStrip hours={b.hours} curfew={b.curfew_hours} limit={b.hourly_limit} peak={b.peak_hour} />
          {(b.slot_level || b.annual_limit) && <p className="caption" style={{ margin: "2px 0 0" }}>
            {b.slot_level ? `Slot level ${b.slot_level}` : ""}{b.slot_level && b.annual_limit ? " · " : ""}{b.annual_limit ? `cap ${compact(b.annual_limit)} a year` : ""}</p>}
        </Fold>)}
      {r?.weekly && r.weekly.length > 1 && (
        <Fold title="Week by week" side="take-offs and landings a day" open>
          <WeekBars weeks={r.weekly} />
          {r.weekly.some((w) => !w.complete) && <p className="caption" style={{ margin: 0 }}>Paler weeks: not all filled in yet, so they miss flights over two hours and some that crossed an even hour (UTC), and read low.</p>}
        </Fold>)}
      {ys.length > 1 && <Fold title="Passengers each year" side={last ? `${compact(last.passengers)} in ${last.year}` : undefined}>
        <YearBars years={ys.map((y) => ({ year: y.year, v: y.passengers }))} label={`${name}: passengers each year`} /></Fold>}
      {r && (r.destinations.length > 0 || !!r.domestic?.length || !!r.international?.length) && (() => {
        const rows = (list: RouteDest[]) => list.map((d) => ({ key: d.icao, label: d.name, v: d.per_day, text: d.per_day.toFixed(d.per_day < 10 ? 1 : 0) }));
        const apart = !!(r.domestic?.length || r.international?.length);
        if (!apart) return (
          <Fold title="Where its flights go" side="flights a day" open>
            <Bars colour="var(--place-airport)" rows={rows(r.destinations)} />
          </Fold>);
        return (<>
          {!!r.international?.length && <Fold title="International" side={`${(r.international_per_day ?? 0).toFixed(r.international_per_day! < 10 ? 1 : 0)} take-offs and landings a day`} open>
            <Bars colour={ROUTE_INTL} rows={rows(r.international)} /></Fold>}
          {!!r.domestic?.length && <Fold title="Domestic" side={`${(r.domestic_per_day ?? 0).toFixed(r.domestic_per_day! < 10 ? 1 : 0)} take-offs and landings a day`} open>
            <Bars colour={ROUTE_DOMESTIC} rows={rows(r.domestic)} /></Fold>}
          <p className="caption" style={{ margin: "2px 0" }}>Both ways: a flight out to a place and one back count as two. Last {r.days} days.
            {r.long != null && r.long < r.days ? ` ${r.long} of these days are fully filled in so far.` : ""}</p>
        </>);
      })()}
      {r && <AirportDayList code={String(p.icao ?? codes[0])} />}
      {typeof p.icao === "string" && p.icao && <AirportTimetable code={p.icao} known={c.timetable} />}
      {!!r?.airlines?.length && (
        <Fold title="Airlines" side="take-offs and landings a day, by flight number" open>
          <Bars rows={r.airlines.map((a) => ({ key: a.code, label: a.code === "-" ? a.name : `${a.name} (${a.code})`, v: a.per_day, text: a.per_day.toFixed(a.per_day < 10 ? 1 : 0) }))} />
        </Fold>)}
      {c.delays?.europe && (
        <p className="small" style={{ margin: "4px 0" }}><b>Delays ({c.delays.europe.month}, EUROCONTROL):</b>{" "}
          {c.delays.europe.arr_delay_min != null ? `${c.delays.europe.arr_delay_min} min a landing held for want of airport room` : "no arrival delay figure"}
          {c.delays.europe.taxi_add_min != null ? `, ${c.delays.europe.taxi_add_min} min extra taxi out` : ""}
          {c.delays.europe.asma_add_min != null ? `, ${c.delays.europe.asma_add_min} min extra holding` : ""}.</p>)}
      {c.delays?.faa && (c.delays.faa.now.length > 0 ? (
        <div className="small" style={{ margin: "4px 0" }}><b className="down">FAA now:</b>{" "}
          {c.delays.faa.now.map((x, i) => <span key={i}>{x.kind}{x.reason ? ` (${x.reason})` : ""}{x.detail ? `: ${x.detail}` : ""}{i < c.delays!.faa!.now.length - 1 ? "; " : ""}</span>)}</div>
      ) : !c.delays.faa.error ? <p className="small muted" style={{ margin: "4px 0" }}>FAA now: no ground stops or delay programmes.</p> : null)}
      {c.lateness && (
        <p className="small" style={{ margin: "4px 0" }}><b>Flights you looked up here:</b>{" "}
          {c.lateness.arrivals > 0 && <>arrived {c.lateness.arrive_avg_min! > 0 ? <span className="down">{c.lateness.arrive_avg_min} min late</span> : "on time"} on average ({c.lateness.arrive_30} of {c.lateness.arrivals} over 30 min)</>}
          {c.lateness.arrivals > 0 && c.lateness.departures > 0 ? "; " : ""}
          {c.lateness.departures > 0 && <>left {c.lateness.leave_avg_min! > 0 ? <span className="down">{c.lateness.leave_avg_min} min late</span> : "on time"} on average ({c.lateness.leave_30} of {c.lateness.departures} over 30 min)</>}.</p>
      )}
      <Tomorrow lat={at.lat} lon={at.lng} skill={c.skill} />
      {missing.length > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>Not kept here: {missing.join("; ")}.</p>}
      <div className="mc-links small">
        {b && <a href={`/transport?tab=congestion&part=airports&airport=${encodeURIComponent(b.icao)}`}>Busy hours</a>}
        <a href={`/transport?tab=routes&airport=${encodeURIComponent(String(p.icao ?? codes[0]))}`}>Routes flown</a>
        {typeof p.country === "string" && /^[A-Z]{3}$/.test(p.country) && <a href={`/layers/airports?country=${p.country}`}>All airports in {p.country}</a>}
        <AskButton title={`${name} (airport)`} parts={() => [{ key: "airport", kind: "data", label: `${name} airport card`, text: [
          perDay != null ? `${name}: ${perDay} take-offs and landings a day` : name, b?.use != null ? `Busiest hour ${b.peak_flights} flights, ${b.use}% of its ${b.against}` : "",
          last ? `Passengers ${last.year}: ${last.passengers}` : "", r ? `Top routes: ${r.destinations.map((d) => `${d.name} ${d.per_day}/day`).join(", ")}` : "",
          r?.international?.length ? `Top international routes: ${r.international.map((d) => `${d.name} ${d.per_day}/day`).join(", ")}` : "",
          r?.domestic_per_day != null ? `Domestic ${r.domestic_per_day}/day, international ${r.international_per_day}/day` : "",
          r?.airlines?.length ? `Airlines: ${r.airlines.map((a) => `${a.name} ${a.per_day}/day`).join(", ")}` : "",
          b?.hours ? `Weekday flights by local hour: ${b.hours.map((h) => h ?? 0).join(", ")}` : "",
          c.timetable ? `Worked-out timetable (from flights seen): ${c.timetable.services} regular flights leaving, ${c.timetable.high} sure, about ${c.timetable.seats_per_day ?? "?"} seats a day` : "",
          wk.length ? `Flights a day by week: ${wk.map((w) => `${dayText(w.from)} ${w.per_day}`).join(", ")}` : "",
          c.delays?.europe ? `EUROCONTROL ${dayText(c.delays.europe.month)}: arrival delay ${c.delays.europe.arr_delay_min} min` : ""].filter(Boolean).join("\n") }]} />
      </div>
    </div>
  );
}

// A clicked city: a short card before its page (Settings > Map page: "City dots open").
export function CityCard({ id }: { id: string }) {
  const got = useCard<CityDetail>(`/cities/${encodeURIComponent(id)}`);
  const dist = useCard<CityDistances>(`/cities/${encodeURIComponent(id)}/distances`, { near: 0 });
  const [f, setF] = useState<PlaceForecast | null>(null);
  const c = got?.data?.city;
  useEffect(() => { if (!c) return; let live = true; placeForecast(c.lat, c.lon).then((d) => live && setF(d)).catch(() => {}); return () => { live = false; }; }, [c?.city_id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!got) return <p className="small muted">Gathering what is kept about this city…</p>;
  if (!c) return <p className="small error">Could not ask the server about this city{got.error ? `: ${got.error}` : ""}.</p>;
  const popS = got.data!.series.find((s) => s.indicator_id === "city_population");
  const pts = (popS?.points ?? []).filter((x) => x.status !== "P" && x.year <= new Date().getFullYear());
  const a = pts[pts.length - 1], b0 = pts.find((x) => a && x.year >= a.year - 10);
  const growth = a && b0 && a.year > b0.year && b0.value ? 100 * ((a.value / b0.value) ** (1 / (a.year - b0.year)) - 1) : null;
  const stress = got.data!.scores?.find((s) => s.id === "stress") ?? got.data!.scores?.[0];
  const now = f?.now, today = f?.daily?.[0];
  const pop = c.population ?? c.geonames_population;
  return (
    <div className="mc">
      <div className="mc-head"><span className="muted small">{[c.admin1, c.country].filter(Boolean).join(", ")}{c.capital === "national" ? " · capital" : ""}</span></div>
      <div className="mc-tiles">
        {pop != null && <div><b>{compact(pop)}</b><span>people{growth != null ? <>, <span className={tone(growth * 5)}>{growth > 0 ? "+" : ""}{growth.toFixed(1)}%</span> a year</> : ""}</span></div>}
        {now?.temp != null && <div><b>{Math.round(now.temp)}°</b><span>now{now.words ? `, ${now.words.toLowerCase()}` : ""}{today?.high != null ? `; high ${Math.round(today.high)}°` : ""}</span></div>}
        {stress && <div><b>{stress.score.toFixed(1)}<small>/10</small></b><span>{stress.name.toLowerCase()}, {ordinalOf(stress.rank)} of {stress.of}</span></div>}
        {c.numbeo_cost_index != null && <div><b>{Math.round(c.numbeo_cost_index)}</b><span>cost of living (New York = 100)</span></div>}
      </div>
      {stress && stress.parts.length > 0 && (
        <Fold title={`${stress.name} parts`} side="0 calm to 10 stressed" open>
          <Bars colour="var(--series-2)" rows={stress.parts.map((x) => ({ key: x.indicator, label: x.name, v: x.points, text: x.points.toFixed(1) }))} />
        </Fold>
      )}
      {dist?.data && dist.data.key.length > 0 && (
        <p className="small" style={{ margin: "4px 0" }}><b>Distance to</b> {dist.data.key.slice(0, 4).map((k) => `${k.name} ${n0(k.km)} km`).join(" · ")}</p>)}
      <div className="mc-links small">
        <a href={`/city/${encodeURIComponent(c.city_id)}`}><b>Open city page</b></a>
        <a href={`/city/${encodeURIComponent(c.city_id)}/inside`}><b>Inside the city, in 3D</b></a>
        <a href={`/stress`}>City stress</a>
        <AskButton title={c.name} entity={c.country_id} parts={() => [{ key: "city", kind: "data", label: `${c.name} city card`, text: [
          `${c.name}, ${c.country ?? c.country_id}: ${pop ?? "?"} people`, stress ? `${stress.name} ${stress.score} (${stress.rank} of ${stress.of}): ${stress.parts.map((x) => `${x.name} ${x.points}`).join(", ")}` : "",
          now?.temp != null ? `Now ${now.temp}°` : ""].filter(Boolean).join("\n") }]} />
      </div>
    </div>
  );
}

const ordinalOf = (n: number) => { const t = n % 100; return `${n}${t >= 11 && t <= 13 ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th")}`; };

// Under a clicked plane: how late this flight was when looked up before, and the weather where it lands.
export function PlaneNote({ callsign, dest }: { callsign: string | null; dest: { lat: number; lon: number; name: string | null } | null }) {
  const got = useCard<{ flights: { date: string; late_arrive_min: number | null; late_leave_min: number | null }[] }>(callsign ? "/live/planes/flight-history" : null, { number: callsign ?? "" });
  const [f, setF] = useState<PlaceForecast | null>(null);
  useEffect(() => { if (!dest) return; let live = true; placeForecast(dest.lat, dest.lon).then((d) => live && setF(d)).catch(() => {}); return () => { live = false; }; }, [dest?.lat, dest?.lon]); // eslint-disable-line react-hooks/exhaustive-deps
  const late = (got?.data?.flights ?? []).map((x) => x.late_arrive_min).filter((m): m is number => typeof m === "number");
  const avg = late.length ? Math.round(late.reduce((a, b) => a + b, 0) / late.length) : null;
  const now = f?.now;
  if (avg == null && now?.temp == null) return null;
  return (
    <div className="mc-sec mc-next small">
      {avg != null && <p style={{ margin: "2px 0" }}><b>This flight before:</b> arrived {avg > 0 ? <span style={{ color: "var(--div-neg-3)" }}>{avg} min late</span> : "on time"} on average ({late.length} lookup{late.length === 1 ? "" : "s"}).</p>}
      {now?.temp != null && dest && <p style={{ margin: "2px 0" }}><b>{dest.name ?? "Where it lands"} now:</b> {Math.round(now.temp)}°{now.words ? `, ${now.words.toLowerCase()}` : ""}{now.wind != null ? `, wind ${Math.round(now.wind)} km/h` : ""}{now.gust != null && now.gust >= 60 ? <span style={{ color: "var(--div-neg-3)" }}> (gusts {Math.round(now.gust)})</span> : null}</p>}
    </div>
  );
}

// ----------------------------------------------------------------------------- any counted dot
type HistoryNear = { count: number; deaths: number; first: number | null;
  worst: { year: number | null; title: string; deaths: number | null; size: number | null; km: number }[] } | null;
type DotCardData = {
  layer: string; found: boolean; one?: string; many?: string; name?: string; size?: number | null; category?: string | null;
  size_label?: string | null; unit?: string | null; decimals?: number; as_of?: number | null;
  country?: { id: string; name: string } | null;
  in_country?: {
    count: number; rank: number; of: number; per_m: number | null; per_m_mid: number | null; per_m_rank: number | null; per_m_of: number;
    size_rank?: number; size_of?: number; size_share?: number | null; size_total?: number;
    mix?: { label: string; by: string; kinds: number; rows: { name: string; count: number; size: number | null; share: number | null; mine: boolean }[] };
    same_kind?: { count: number; built_mid: number };
  } | null;
  nearby?: { km: number; count: number; rows: { name: string; km: number; size: number | null }[] } | null;
  hazard?: {
    people?: { km: number[]; count: (number | null)[] };
    since?: { count: number; km: number; from: string; biggest: { name: string; size: number | null; date: string } | null } | null;
    big_near?: { count: number; km: number; min: number };
    quakes_lately?: { count: number; km: number; days: number; biggest: number | null };
    history?: HistoryNear;
    week?: { count: number | null; rank: number | null; of: number };
    kept?: { from: string; days: number; this_week: number | null; year_before: number | null; year_from: string };
    fighting?: { count: number; km: number; days: number };
  };
  grid_now?: string;
};

const one = (v: number | null | undefined, d = 1) => (typeof v === "number" ? v.toFixed(v >= 10 ? 0 : d) : "–");

// The card under a clicked dot of any counted layer (hospitals, power plants, earthquakes, fires...):
// where it stands in its country, the country's mix, others close by, and for hazards the people
// nearby and what happened here before (/map/card/{layer}).
export function DotCard({ layer, at, name, built, when, size }: { layer: string; at: { lng: number; lat: number }; name?: string; built?: unknown; when?: string; size?: number }) {
  const got = useCard<DotCardData>(`/map/card/${encodeURIComponent(layer)}`, { lat: at.lat, lon: at.lng, name });
  if (!got) return <p className="small muted">Gathering more about it…</p>;
  const c = got.data;
  if (!c || !c.found) return got.error ? <p className="small muted">More about it could not be fetched: {got.error}</p> : null;
  const ic = c.in_country, h = c.hazard, cn = c.country?.name ?? "its country";
  const unit = c.unit ? ` ${c.unit}` : "";
  const by = ic?.mix?.by === "count" ? "" : ic?.mix?.by ?? "";
  const year = typeof built === "number" ? built : typeof built === "string" ? parseInt(built.slice(0, 4), 10) : NaN;
  const text = () => [
    `${c.name} (${c.one}${c.country ? `, ${cn}` : ""})`,
    ic ? `${cn} has ${ic.count} ${c.many}, ${ordinalOf(ic.rank)} of ${ic.of} countries; ${one(ic.per_m)} per million people (middle country ${one(ic.per_m_mid)})` : "",
    ic?.size_rank ? `${c.size_label}: ${c.size}${unit}, ${ordinalOf(ic.size_rank)} of ${ic.size_of} in ${cn}${ic.size_share != null ? `, ${ic.size_share}% of the listed total` : ""}` : "",
    ic?.mix ? `${ic.mix.label} in ${cn}: ${ic.mix.rows.map((r) => `${r.name} ${r.share}%`).join(", ")}` : "",
    h?.people ? `People nearby: ${h.people.km.map((k, i) => `${h.people!.count[i] ?? "?"} within ${k} km`).join(", ")}` : "",
    h?.history ? `Past events within reach: ${h.history.count}, ${h.history.deaths} deaths; worst ${h.history.worst.map((w) => `${w.year} ${w.title} (${w.deaths ?? 0} deaths)`).join("; ")}` : "",
  ].filter(Boolean).join("\n");
  return (
    <div className="mc mc-dot">
      {ic && (
        <div className="mc-tiles">
          <div><b>{n0(ic.count)}</b><span>{c.many} in {cn}, {ordinalOf(ic.rank)} of {ic.of} countries</span></div>
          {ic.per_m != null && <div><b>{one(ic.per_m)}</b><span>per million people{ic.per_m_mid != null ? `; middle country ${one(ic.per_m_mid)}` : ""}</span></div>}
          {ic.size_rank != null && c.size != null && <div><b>{c.size.toLocaleString(undefined, { maximumFractionDigits: c.decimals ?? 0 })}<small>{unit}</small></b>
            <span>{(c.size_label ?? "size").toLowerCase()}, {ordinalOf(ic.size_rank)} of {ic.size_of} in {cn}{ic.size_share != null ? `; ${ic.size_share}% of its total` : ""}</span></div>}
          {ic.same_kind && Number.isFinite(year) && <div><b>{year}</b><span>built; most {c.category?.toLowerCase()} {c.many} in {cn} date from about {ic.same_kind.built_mid}</span></div>}
        </div>
      )}
      {ic?.mix && ic.mix.rows.length > 1 && (
        <Fold title={`By ${ic.mix.label.toLowerCase()} in ${cn}`} side={`${by ? `share of ${by}` : "share of the count"}; bold: this one`} open>
          <div className="mc-mix">
            {ic.mix.rows.map((r) => (
              <div key={r.name} className={r.mine ? "row mine" : "row"}><span title={r.mine ? `${r.name}: this one's kind` : r.name}>{r.name}</span>
                <i style={{ width: `${Math.max(1, r.share ?? 0)}%` }} /><b>{r.share != null ? `${r.share}%` : "–"}</b></div>))}
          </div>
          {ic.mix.kinds > ic.mix.rows.length && <p className="small muted" style={{ margin: "2px 0 0" }}>{ic.mix.kinds - ic.mix.rows.length} smaller {ic.mix.kinds - ic.mix.rows.length === 1 ? "kind" : "kinds"} not shown.</p>}
        </Fold>
      )}
      {h?.people && h.people.count.some((x) => x != null) && (
        <p className="small" style={{ margin: "4px 0" }}><b>People nearby:</b>{" "}
          {h.people.km.map((k, i) => `${h.people!.count[i] != null ? compact(h.people!.count[i]!) : "?"} within ${k} km`).join(", ")}
          <span className="muted"> (population grid, 2025)</span></p>
      )}
      {h?.week && h.week.count != null && (
        <p className="small" style={{ margin: "4px 0" }}><b>{cn} this week:</b> {n0(h.week.count)} fires seen, {ordinalOf(h.week.rank ?? 0)} most of {h.week.of} countries
          {h.kept && h.kept.this_week != null && h.kept.year_before != null && h.kept.year_before > 0 && (
            <> · <span className={tone(100 * (h.kept.this_week / h.kept.year_before - 1))}>{pct(100 * (h.kept.this_week / h.kept.year_before - 1))}</span> against the same week last year</>)}.</p>
      )}
      {h?.kept && (h.kept.year_before == null) && (
        <p className="small muted" style={{ margin: "2px 0" }}>Daily fire counts kept since {dayText(h.kept.from)}; against last year from {h.kept.year_from}.</p>
      )}
      {h?.fighting && (
        <p className="small" style={{ margin: "4px 0" }}><span className="mc-badge bad">fighting nearby</span> {h.fighting.count} events of fighting or unrest within {h.fighting.km} km in the last {h.fighting.days} days: it may not be a wildfire.</p>
      )}
      {h?.quakes_lately && (
        <p className="small" style={{ margin: "4px 0" }}><b>Quakes within {h.quakes_lately.km} km, last {h.quakes_lately.days} days:</b>{" "}
          {h.quakes_lately.count ? `${h.quakes_lately.count}, biggest magnitude ${one(h.quakes_lately.biggest)}` : "none in the list"}.</p>
      )}
      {h?.since && (
        <p className="small" style={{ margin: "4px 0" }}><b>Since then within {h.since.km} km:</b>{" "}
          {h.since.count ? <>{n0(h.since.count)} quakes in the list{h.since.biggest ? `, biggest magnitude ${one(h.since.biggest.size)} on ${dayText(h.since.biggest.date)}` : ""}</> : "none in the list"}.</p>
      )}
      {h?.big_near && <p className="small" style={{ margin: "4px 0" }}><b>Magnitude {h.big_near.min} or more within {h.big_near.km} km since 1900:</b> {n0(h.big_near.count)}.</p>}
      {h?.history && (
        <Fold title={layer === "volcanoes" ? "Eruptions here before" : "Deadly quakes near here before"}
          side={`${n0(h.history.count)} kept${h.history.first != null ? ` since ${dayText(h.history.first)}` : ""}, ${n0(h.history.deaths)} deaths`} open>
          <table className="mc-rows"><tbody>{h.history.worst.map((w, i) => (
            <tr key={i}><td className="muted">{w.year ?? "?"}</td><td>{w.title}{layer !== "volcanoes" ? <span className="muted"> {w.km} km away</span> : ""}</td>
              <td className="n"><b>{w.deaths ? `${n0(w.deaths)} deaths` : w.size != null ? (layer === "volcanoes" ? `VEI ${w.size}` : `M ${w.size}`) : ""}</b></td></tr>))}</tbody></table>
        </Fold>
      )}
      {c.nearby && (
        <p className="small" style={{ margin: "4px 0" }}><b>{c.nearby.count} more within {c.nearby.km} km:</b>{" "}
          {c.nearby.rows.map((r) => `${r.name} (${r.km} km)`).join(", ")}{c.nearby.count > c.nearby.rows.length ? "…" : ""}</p>
      )}
      {c.as_of && <p className="small muted" style={{ margin: "2px 0" }}>The list was last brought up to date in {dayText(c.as_of)}: newer ones are missing.</p>}
      <div className="mc-links small">
        {c.grid_now && <a href={`/entity/${c.grid_now}#grid_now`}>Grid now in {cn}</a>}
        {layer === "earthquakes" && when && <EventScreenButton at={at} day={when} name={name} size={size} />}
        <AskButton title={`${c.name} (${c.one})`} entity={c.country?.id} parts={() => [{ key: "dot", kind: "data", label: `${c.name} map card`, text: text() }]} />
      </div>
    </div>
  );
}

// A quake on the map opened as an event (Events > Big events): its USGS record when there is one, then the event screen.
function EventScreenButton({ at, day, name, size }: { at: { lng: number; lat: number }; day: string; name?: string; size?: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const go = () => {
    setBusy(true);
    openEvent({ kind: "EQ", lon: at.lng, lat: at.lat, day: day.slice(0, 10), title: name, size: size ?? null })
      .then((ev) => router.push(eventHref(ev.id)))
      .catch((e) => { setErr(String(e.message || e)); setBusy(false); });
  };
  return <>
    <button className="small" onClick={go} disabled={busy} title="Shaking, people exposed, aftershocks, news and pictures before and after">{busy ? "Opening…" : "Event screen"}</button>
    {err && <span className="error small">{err}</span>}
  </>;
}
