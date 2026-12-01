"use client";

// The richer map cards for shipping (one ask each, /transport/card/...): a clicked port (the
// Ports, Ports against normal and Every port layers share it), a chokepoint, and the short note
// on the port a clicked ship is heading to. Each part shows only when the app keeps it for that
// place; a line at the foot says what is not kept there. The monthly history chart stays, folded.
import { useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import PlaceHistory from "@/components/PlaceHistory";
import { get } from "@/lib/api";
import { compact } from "@/lib/format";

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
        : <rect key={b.week} x={x(i) - step / 2} y={0} width={step} height={H} fill={BAND_COLOUR[b.cause] ?? "var(--muted)"} opacity={0.22}><title>{b.week}: {b.cause}</title></rect>; })}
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
    get<T | null>(path, params).then((d) => live && setGot({ key, data: d }))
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
              <td className="muted">{d.from ? `from ${d.from}` : ""}</td></tr>))}</tbody></table>
        </Fold>
      )}
      {c.strike && (
        <Fold title="Strike watch" side={c.strike.union ?? c.strike.name} open={c.strike.level !== "low"}>
          <p className="small" style={{ margin: "2px 0" }}>{c.strike.status ?? "Agreement"}{c.strike.end ? `, ends ${c.strike.end}` : ", end date not known"}.
            {" "}Rule-of-thumb chance of a strike before then: <span className={`mc-badge ${c.strike.level === "low" ? "plain" : "bad"}`}>{c.strike.level}, {Math.round(c.strike.chance * 100)}%</span></p>
          {c.strike.call && <p className="mc-call small"><b>{c.strike.call.chance != null ? `${Math.round(c.strike.call.chance * 100)}%` : "?"}</b>
            <span>Logged call: {c.strike.call.question} Due {c.strike.call.due}.</span></p>}
        </Fold>
      )}
      {c.links.length > 0 && (
        <Fold title={`Where ${c.name}'s ships go next`} side="share of its capacity">
          <p className="small" style={{ margin: "2px 0" }}>{c.links.map((l) => `${l.name}${l.share != null ? ` ${l.share}%` : ""}${l.days != null ? ` (${l.days} days)` : ""}`).join(", ")}</p>
        </Fold>
      )}
      {c.biggest && <p className="small" style={{ margin: "3px 0" }}><b>Biggest hit kept:</b> {c.biggest.title}, {c.biggest.start.slice(0, 7)}: <span className="down">{pct(c.biggest.worst_pct)}</span> at worst{c.biggest.recover_days != null ? `, back in ${c.biggest.recover_days} days` : ", not back yet"}</p>}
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
  if (c.strike) out.push(`Strike watch: ${c.strike.name}, ends ${c.strike.end ?? "?"}, chance ${Math.round(c.strike.chance * 100)}%`);
  if (c.biggest) out.push(`Biggest hit: ${c.biggest.title} ${c.biggest.start} ${c.biggest.worst_pct}%`);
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
      <div className="mc-head"><span className="muted small">{n.as_of ? `30 days to ${n.as_of}, against the same days a year before` : "No daily figures stored yet"}</span>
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
      {c.biggest && <p className="small" style={{ margin: "4px 0" }}><b>Biggest hit kept:</b> {c.biggest.title}, {c.biggest.start.slice(0, 7)}: <span className="down">{pct(c.biggest.worst_pct)}</span> at worst{c.biggest.recover_days != null ? `, back in ${c.biggest.recover_days} days` : ", not back yet"}</p>}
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
          c.strike ? `strike watch ${c.strike.level}${c.strike.end ? ` (agreement ends ${c.strike.end})` : ""}` : null].filter(Boolean).join("; ") || "Nothing unusual kept"}.
        {mine && typeof mine.late_h === "number" ? ` Its own list has this ship ${mine.late_h > 2 ? `${Math.round(mine.late_h)} h late` : "on time"}.` : ""}
      </p>
      <a href={`/transport?tab=pressure&place=port:${encodeURIComponent(c.id)}`}>{c.name}: port pressure</a>
      {lv && <> · <a href={`/live?tab=ports&port=${encodeURIComponent(lv.id)}`}>Ports tab</a></>}
    </div>
  );
}
