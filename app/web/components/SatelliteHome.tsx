"use client";

// Satellite > What changed?: a short list of things that changed lately near the places you care about,
// seen in satellite pictures or in ship tracking. One "Where" menu, chips for the kind of change (their
// counts add up), about ten cards first, and on each card the evidence to judge it by (pictures before
// and after, or a ship's track) with one question you can answer by looking.

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import AskButton from "@/components/AskButton";
import Grid from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { ATTRIBUTION, ESRI_ATTRIBUTION, ESRI_NOW, tileUrl } from "@/lib/maplook";
import { refreshSettings, useSettings } from "@/lib/settings";
import { addZone, removeZone, zoneList } from "@/lib/zones";
import { CONF_LABEL, confClass, notNow, PLANT_STATE, satEvidence, satHome, satPicUrl, type SatCommodity, type SatDoor, type SatEvidence, type SatFind,
  type SatHome, setWatchMark, type MarkKind } from "@/lib/watches";

const DOOR_LABEL: Record<SatDoor, string> = { near: "Near me", news: "In the news", commodity: "Tied to a commodity" };
const DOOR_ALL: Record<SatDoor, string> = { near: "Everything near me", news: "Everything in the news", commodity: "" };
const COMMODITIES: [string, string][] = [["wheat", "Wheat"], ["maize", "Maize"], ["rice", "Rice"], ["soybeans", "Soybeans"], ["dairy", "Dairy"],
  ["oil", "Oil"], ["gas", "Gas"], ["coal", "Coal"], ["copper", "Copper"], ["steel", "Steel"], ["lithium", "Lithium"]];
const KIND_COLOUR: Record<string, string> = { land: "#1c7ed6", farm: "#2b8a3e", ship: "#c92a2a", disaster: "#e03131", plant: "#f59f00",
  project: "#5f3dc4", zone: "#0b7285" };
const CHECK_CLASS: Record<string, string> = { agrees: "check-agrees", differs: "check-differs", unclear: "check-unclear", usual: "check-agrees" };
const SHIPS = new Set(["dark", "meet"]);
// What the map shows under the dots: the plain map, a sharp satellite photo (Esri, for looking only), or
// the 10 m cloudless picture (EOX Sentinel-2 2020, from the map files when Settings > Map uses them).
const UNDER: { id: string; label: string }[] = [{ id: "plain", label: "Plain map" }, { id: "photo", label: "Satellite photo" }, { id: "s2", label: "Satellite 10 m" }];
const UNDER_KEY = "worldmodel-sat-under";
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const colour = (f: SatFind) => KIND_COLOUR[f.kind_of] ?? "#495057";

export default function SatelliteHome({ door: door0, pick: pick0, kind: kind0, onDoor }: { door?: string | null; pick?: string | null; kind?: string | null;
  onDoor?: (door: SatDoor, pick: string, kind: string) => void }) {
  const s = useSettings();
  const [door, setDoor] = useState<SatDoor>(door0 === "news" || door0 === "commodity" ? door0 : "near");
  const [pick, setPick] = useState<string | null>(pick0 ?? null);
  const [kind, setKind] = useState<string>(kind0 || "all");
  const [more, setMore] = useState(false);
  const [sure, setSure] = useState(true);
  const [got, setGot] = useState<SatHome | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, string>>({});
  const [naming, setNaming] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null); // the find picked on the map or in the list
  const map = useRef<maplibregl.Map | null>(null);
  const moved = useRef(false); // the person moved the map: stop fitting it to the finds
  const [under, setUnder] = useState<string>(() => { try { return localStorage.getItem(UNDER_KEY) || "photo"; } catch { return "photo"; } });
  const pickUnder = (u: string) => { setUnder(u); try { localStorage.setItem(UNDER_KEY, u); } catch { /* not kept */ } };
  const raster = useMemo(() => under === "photo" ? { tiles: ESRI_NOW, attribution: ESRI_ATTRIBUTION, maxzoom: 19, over: true, opacity: 1 }
    : under === "s2" ? { tiles: tileUrl("satellite", { map_tiles: s.map_tiles, night_year: s.night_year }), attribution: ATTRIBUTION.satellite, maxzoom: 15, over: true, opacity: 1 }
      : null, [under, s.map_tiles, s.night_year]);
  const places = s.sat_places ?? {};
  const placeKey = JSON.stringify(places);

  useEffect(() => {
    let live = true;
    setErr(null);
    satHome(door, pick, kind, more, sure).then((d) => { if (live) { setGot(d); if (d.pick !== pick) setPick(d.pick); if (d.kind !== kind) setKind(d.kind); } })
      .catch((e) => { if (live) setErr(errText(e)); });
    return () => { live = false; };
  }, [door, pick, kind, more, sure, placeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const choose = (d: SatDoor, p: string | null, k = "all") => {
    setDoor(d); setPick(p); setKind(k); setMore(false); setGot(null); onDoor?.(d, p ?? "", k);
  };
  const pickKind = (k: string) => { setKind(k); setMore(false); onDoor?.(door, pick ?? "", k); };
  const finds = got && got.door === door ? got.finds : [];

  // One numbered dot per card, the same number as its card (a group of ships is one bigger dot).
  const marks: MapMark[] = useMemo(() => finds.map((f, i) => ({ f, i })).filter(({ f }) => f.lon != null && f.lat != null).map(({ f, i }) => ({
    key: f.id, lng: f.lon as number, lat: f.lat as number, color: colour(f), r: (focus === f.id ? 13 : 9) + (f.members ? 3 : 0),
    opacity: focus && focus !== f.id ? 0.45 : 1, text: f.members ? `${i + 1} (${f.members.length} ships)` : String(i + 1),
    label: `<b>${i + 1}. ${f.title.replace(/[<>&]/g, "")}</b>${f.age ? `<br/>${f.age}` : ""}<br/><i>Click to show its card</i>`,
  })), [finds, focus]);
  const unmapped = finds.length - marks.length;

  // Fit the map to the cards shown (or the place picked). Done again when the map's box changes size
  // (it can be fitted while still 0 px wide, which left it zoomed right out) until the person moves it.
  const fitAll = () => {
    const m = map.current;
    if (!m) return;
    const box = pick?.startsWith("place:") ? places[pick.slice(6)] : null;
    if (box) { m.fitBounds([[box[0], box[1]], [box[2], box[3]]], { padding: 30, duration: 0 }); return; }
    if (!marks.length) return;
    const lons = marks.map((k) => k.lng), lats = marks.map((k) => k.lat);
    // Pacific-centred: a spread over the date line is fitted the short way round.
    const east = lons.map((x) => (x < 0 ? x + 360 : x));
    const wrap = Math.max(...east) - Math.min(...east) < Math.max(...lons) - Math.min(...lons);
    const xs = wrap ? east : lons;
    const b: [[number, number], [number, number]] = [[Math.min(...xs), Math.min(...lats)], [Math.max(...xs), Math.max(...lats)]];
    if (b[1][0] - b[0][0] < 0.5 && b[1][1] - b[0][1] < 0.5) m.jumpTo({ center: [xs[0], lats[0]], zoom: 7 });
    else m.fitBounds(b, { padding: 40, maxZoom: 7, duration: 0 });
  };
  const fitRef = useRef(fitAll);
  fitRef.current = fitAll;
  const fitKey = `${pick ?? ""}|${marks.map((k) => k.key).join(",")}`;
  useEffect(() => { setFocus(null); moved.current = false; fitAll(); }, [fitKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const onMap = (m: maplibregl.Map | null) => {
    map.current = m;
    if (!m) return;
    m.on("resize", () => { if (!moved.current) fitRef.current(); });
    m.on("load", () => { if (!moved.current) fitRef.current(); });
    const mine = (e: { originalEvent?: unknown }) => { if (e.originalEvent) moved.current = true; };
    m.on("dragstart", mine);
    m.on("zoomstart", mine);
    setTimeout(() => fitRef.current(), 0);
  };

  // Show one find: zoom to it on the map and bring its card into view.
  const show = (f: SatFind, scroll: boolean) => {
    setFocus(f.id);
    const m = map.current;
    if (m && f.lon != null && f.lat != null) m.flyTo({ center: [f.lon, f.lat], zoom: Math.max(m.getZoom(), 6), duration: 600 });
    if (scroll) document.getElementById(`sat-find-${f.id}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };

  // An answer to a card's question. For a group of ships it counts for each ship in it.
  const answer = (f: SatFind, v: "yes" | "no" | "unsure" | "hide") => {
    const ship = SHIPS.has(f.watch);
    const words = v === "unsure" || v === "hide"
      ? "Hidden for a month; it comes back sooner only if it grows. Not counted as right or wrong"
      : ship ? (v === "yes" ? "Noted as worth showing. Ship cards you find interesting keep this watch showing its less sure finds"
                            : "Noted as not worth showing. Once most ship cards get this answer, this watch shows only its surest")
        : v === "yes" ? "Noted as a real change. A watch whose finds are often real shows more of its less sure finds"
          : "Noted as a false alarm. A watch often wrong shows only its surest finds from now on";
    setDone((d) => ({ ...d, [f.id]: words }));
    const items = f.members ?? [{ id: f.id, mark_kind: f.mark_kind || f.watch, mark_id: f.mark_id || f.id, confidence: f.confidence, lon: f.lon, lat: f.lat, title: f.title }];
    for (const m of items) {
      if (v === "unsure" || v === "hide") notNow(m.id, f.members ? undefined : f.size).catch(() => undefined);
      else setWatchMark((m.mark_kind || f.watch) as MarkKind, m.mark_id || m.id, v, { confidence: m.confidence, lon: m.lon, lat: m.lat, label: m.title }).catch(() => undefined);
    }
  };
  const addPlace = (name: string) => {
    const m = map.current;
    const n = name.trim().slice(0, 40);
    if (!m || !n) return;
    const b = m.getBounds();
    const box = [Math.max(-180, b.getWest()), Math.max(-90, b.getSouth()), Math.min(180, b.getEast()), Math.min(90, b.getNorth())].map((v) => Math.round(v * 1e4) / 1e4);
    // a watched place is a zone (Satellite > My zones), checked weekly; the zone list keeps sat_places in step
    addZone({ name: n, bbox: box, kind: "box", group: "Places I watch" }, false).then(() => refreshSettings())
      .then(() => { setNaming(null); choose("near", `place:${n}`); }).catch((e) => setErr(errText(e)));
  };
  const dropPlace = (n: string) => {
    zoneList().then((l) => { const z = l.zones.find((x) => x.name.slice(0, 40) === n); return z ? removeZone(z.id) : undefined; })
      .then(() => refreshSettings()).then(() => choose("near", "all")).catch((e) => setErr(errText(e)));
  };
  const boxes = Object.entries(places).map(([name, b]) => ({ name, west: b[0], south: b[1], east: b[2], north: b[3] }));

  // The Where menu: every way in, with the counts it has.
  const here = got && got.door === door ? got : null;
  const opts = (d: SatDoor): { id: string; label: string }[] => {
    if (here && d === door) return here.chips.map((c) => ({ id: c.id, label: `${c.label} (${c.count})` }));
    if (d === "commodity") return COMMODITIES.map(([id, label]) => ({ id: `commodity:${id}`, label }));
    return [{ id: "all", label: `${DOOR_ALL[d]}${got ? ` (${got.doors[d] ?? 0})` : ""}` }];
  };
  const whereValue = `${door}|${pick ?? (door === "commodity" ? "" : "all")}`;
  const total = here?.kinds[0]?.count ?? 0;
  const whereWords = here ? (here.chips.find((c) => c.id === here.pick)?.label ?? DOOR_LABEL[door]) : "";
  const kindWords = here ? here.kinds.slice(1).map((k) => `${k.count} ${k.label.toLowerCase()}`).join(", ") : "";

  return (
    <div className="sat-home">
      <div className="row sat-where">
        <label className="small muted" htmlFor="sat-where">Where</label>
        <select id="sat-where" value={whereValue} onChange={(e) => { const [d, p] = e.target.value.split("|"); choose(d as SatDoor, p || null); }}>
          {(["near", "news", "commodity"] as SatDoor[]).map((d) => (
            <optgroup key={d} label={DOOR_LABEL[d]}>
              {opts(d).map((o) => <option key={o.id} value={`${d}|${o.id}`}>{o.label}</option>)}
            </optgroup>))}
        </select>
        {door === "near" && pick?.startsWith("place:") && (
          <button className="link small" onClick={() => dropPlace(pick.slice(6))}>Stop watching {pick.slice(6)}</button>)}
        {door === "near" && (naming == null
          ? <button className="chip" onClick={() => setNaming("")} title="Watch the area the map shows now, checked weekly">+ Watch the map&apos;s view</button>
          : <form onSubmit={(e) => { e.preventDefault(); addPlace(naming); }} className="row small" style={{ gap: 6 }}>
              <input autoFocus value={naming} onChange={(e) => setNaming(e.target.value)} placeholder="Name this place" aria-label="Place name" maxLength={40} />
              <button type="submit" disabled={!naming.trim()}>Watch it</button>
              <button type="button" onClick={() => setNaming(null)}>Cancel</button>
            </form>)}
      </div>
      {here && (
        <div className="chips-row sat-kinds" role="group" aria-label="Kind of change">
          <span className="small muted">What</span>
          {here.kinds.map((k) => (
            <button key={k.id} className={`chip${here.kind === k.id ? " on" : ""}`} aria-pressed={here.kind === k.id} onClick={() => pickKind(k.id)}>
              {k.id !== "all" && <i className="sat-dot" style={{ background: KIND_COLOUR[k.id] }} />}{k.label} <span className={here.kind === k.id ? "small" : "muted small"}>{k.count}</span></button>))}
        </div>)}
      {here && total > 0 && (
        <p className="sat-sum small">
          <b>{finds.length < total ? `${finds.length} worth a look` : `${total} ${total === 1 ? "change" : "changes"}`}</b>
          {finds.length < total ? ` of ${total}` : ""} · {whereWords}{here.kind === "all" && kindWords ? `: ${kindWords}` : ""}.
          {here.kind === "all" && !more && finds.length < total ? " Surest first, at most 3 of a kind." : ""}</p>)}
      {got?.commodity && got.door === "commodity" && (
        <p className="small" style={{ margin: "0 0 8px" }}><b>{got.commodity.name}</b>: <Link href={got.commodity.href}>production, trade and prices</Link></p>)}
      {err && <p className="small error">{err}</p>}
      <div className="sat-body">
        <div className="sat-map-col">
          <div className="seg small sat-under" role="radiogroup" aria-label="Under the dots">
            {UNDER.map((u) => <button key={u.id} role="radio" aria-checked={under === u.id} className={under === u.id ? "on" : ""} onClick={() => pickUnder(u.id)}>{u.label}</button>)}
          </div>
          <div className="map-box sat-map">
            <WorldMap fill values={[]} unit="" decimals={0} diverging={false} marks={marks} boxes={boxes} onPick={() => {}} hideScale ownView
              raster={raster} zoomTo={under === "photo" ? 18 : under === "s2" ? 14 : 0}
              onMap={onMap} onMark={(key) => { const f = finds.find((x) => x.id === key); if (f) show(f, true); }} />
          </div>
          <div className="sat-map-note small">
            <span className="row" style={{ gap: 10, flexWrap: "wrap" }}>{here?.kinds.slice(1).map((k) => (
              <span key={k.id} style={{ marginRight: 10 }}><i className="sat-dot" style={{ background: KIND_COLOUR[k.id] }} />{k.label}</span>))}</span>
            {marks.length > 0 && <span>Each dot has its card&apos;s number{unmapped > 0 ? ` (${unmapped} without a place not shown)` : ""}; click one to match them up.</span>}
            {marks.length > 0 && <button className="link" onClick={() => { moved.current = false; setFocus(null); fitAll(); }}>Show all on the map</button>}
          </div>
        </div>
        <div className="sat-finds">
          {!got && !err && <p className="muted small">Looking at what the watches found…</p>}
          {here && !finds.length && (
            <p className="muted small">Nothing here at the moment. Finds come from the watches (fields, farming regions, buildings and land, ships, slicks and events);
              {door === "near" ? " watch the map's view to add a place of your own." : " try another choice above."}</p>)}
          {finds.map((f, i) => (
            <Card key={f.id} f={f} n={i + 1} on={focus === f.id} done={done[f.id]} onShow={() => show(f, false)} onAnswer={(v) => answer(f, v)} />))}
          {!!here?.more && (
            <button className="link small" onClick={() => setMore(true)}>
              Show {here.more} more{here.more_kinds.length ? ` (${here.more_kinds.map((k) => `${k.count} ${k.label.toLowerCase()}`).join(", ")})` : ""}</button>)}
          {more && !!finds.length && <button className="link small" onClick={() => setMore(false)}>Show only the first few</button>}
        </div>
      </div>
      {got?.commodity && got.door === "commodity" && <CommodityWatch c={got.commodity} />}
      {here && (
        <div className="sat-foot small muted">
          <span>{sure ? <>Showing the surest finds.{here.held_back > 0 && <> <button className="link" onClick={() => setSure(false)}>Show {here.held_back} less sure ones too</button></>}</>
            : <>Showing less sure finds too (marked). <button className="link" onClick={() => setSure(true)}>Only the surest</button></>}</span>
          <details className="sat-how"><summary>How this works{here.setup.length ? ` · ${here.setup.length} way${here.setup.length === 1 ? "" : "s"} to get more` : ""}</summary>
            <p>Every card is a possibility to check, not a finding. It says where it comes from (a satellite picture, or ship tracking, which is not a picture),
              how old that is, and how sure the watch is. Your answer to its question tunes that watch: one whose finds you often call real shows more of its less
              sure finds; one you often call a false alarm shows only its surest (<Link href="/spotting?tab=regions&view=checks">the rules for each watch</Link>).
              &quot;Can&apos;t tell&quot; and &quot;Hide a month&quot; are not counted either way.</p>
            {here.notes.map((n) => <p key={n}>{n}</p>)}
            {!!here.setup.length && <ul>{here.setup.map((x) => <li key={x.text}>{x.text} <Link href={x.href}>{x.label}</Link></li>)}</ul>}
          </details>
        </div>)}
    </div>
  );
}

// One card: what changed, where it comes from, the evidence and its one question.
function Card({ f, n, on, done, onShow, onAnswer }: { f: SatFind; n: number; on: boolean; done?: string; onShow: () => void;
  onAnswer: (v: "yes" | "no" | "unsure" | "hide") => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [ev, setEv] = useState<SatEvidence | null>(null);
  const [evErr, setEvErr] = useState<string | null>(null);
  // The evidence is worked out only once the card is on screen (it may look up pictures).
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let live = true;
    const io = new IntersectionObserver((es) => {
      if (!es.some((e) => e.isIntersecting)) return;
      io.disconnect();
      satEvidence(f).then((d) => { if (live) setEv(d); }).catch((e) => { if (live) setEvErr(errText(e)); });
    }, { rootMargin: "200px" });
    io.observe(el);
    return () => { live = false; io.disconnect(); };
  }, [f.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const col = colour(f);
  return (
    <div ref={ref} id={`sat-find-${f.id}`} className={`sat-find${done ? " worth-done" : ""}${on ? " on" : ""}`}>
      <div className="worth-head">
        {f.lon != null && f.lat != null
          ? <button className="sat-num" style={{ background: col }} onClick={onShow} title="Show this on the map" aria-label={`Show ${n} on the map`}>{n}</button>
          : <span className="sat-num" style={{ background: col }} title="This has no single place on the map">{n}</span>}
        <b>{f.title}</b>
        {f.confidence && <span className={`chip-conf ${confClass(f.confidence)}`}>{CONF_LABEL[f.confidence]}</span>}
        {f.less_sure && <span className="small muted">less sure</span>}
      </div>
      <div className={`sat-src sat-src-${f.source_kind}`}>{f.source}{f.age ? ` · ${f.age}` : ""}</div>
      <p className="small" style={{ margin: "2px 0" }}>{f.why ? `${f.why[0].toUpperCase()}${f.why.slice(1)}.` : ""}</p>
      {f.members && (
        <details className="small"><summary>The {f.members.length} ships</summary>
          <ol className="sat-members">{f.members.map((m) => (
            <li key={m.id}>{m.open ? <Link href={m.open}>{m.title}</Link> : m.title}{m.jump_km != null ? `, heard again ${m.jump_km} km away` : ", not heard again yet"}</li>))}</ol>
        </details>)}
      {f.check_words && <p className={`small ${CHECK_CLASS[f.check ?? ""] ?? ""}`} style={{ margin: "2px 0" }}>{f.check_words}</p>}
      {ev ? <Evidence ev={ev} f={f} /> : evErr ? <p className="small muted">The pictures could not be had: {evErr}</p> : <p className="small muted">Getting the pictures…</p>}
      {done ? <p className="small muted">{done}.</p> : (
        <div className="sat-ask">
          <div className="small"><b>{ev ? ev.question.text : "Is this a real change?"}</b></div>
          <div className="chips-row small">
            {(ev?.question.answers ?? [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }, { value: "unsure", label: "Can't tell" }]).map((a) => (
              <button key={a.value} onClick={() => onAnswer(a.value)}>{a.label}</button>))}
            <button onClick={() => onAnswer("hide")} title="Not interested now: hidden for a month, not counted as right or wrong">Hide a month</button>
          </div>
        </div>)}
      <div className="chips-row small sat-links">
        <Link href={f.open}>{f.open_label}</Link>
        {(f.so_what.text || f.so_what.links.length > 0) && (
          <details><summary>Why it matters</summary><p style={{ margin: "2px 0" }}>{f.so_what.text}
            {f.so_what.links.map((l, k) => <span key={l.href}>{k ? " · " : " "}<Link href={l.href}>{l.label}</Link></span>)}</p></details>)}
        <AskButton title={`Satellite: ${f.title}`} parts={() => [
          { key: "find", kind: "description", label: "The find", text: `${f.title}. Source: ${f.source}. How sure: ${f.confidence ?? "not given"}. Why: ${f.why}. ${f.age ?? ""}` },
          { key: "sowhat", kind: "description" as const, label: "Near it and what it bears on", text: `${f.so_what.text} ${f.near.map((x) => `${x.name} (${x.layer}, ${x.km} km)`).join("; ")}` },
          ...(f.check_words ? [{ key: "check", kind: "description" as const, label: "Against official figures", text: f.check_words }] : []),
        ]} />
      </div>
    </div>
  );
}

// Web Mercator: where a point falls on a picture centred on `c` at zoom `z`, `size` px across.
function px(lon: number, lat: number, c: number[], z: number, size: number): [number, number] {
  const n = 256 * 2 ** z;
  const X = (x: number) => ((x + 180) / 360) * n;
  const Y = (y: number) => ((1 - Math.asinh(Math.tan((Math.max(-85, Math.min(85, y)) * Math.PI) / 180)) / Math.PI) / 2) * n;
  let dx = lon - c[0];
  if (dx > 180) dx -= 360;
  if (dx < -180) dx += 360;
  return [X(c[0] + dx) - X(c[0]) + size / 2, Y(lat) - Y(c[1]) + size / 2];
}

function Evidence({ ev, f }: { ev: SatEvidence; f: SatFind }) {
  const e = ev.evidence;
  const S = 320;
  if (e.kind === "none") return null;
  if (e.kind === "pair") {
    const lon = f.lon as number, lat = f.lat as number;
    return (
      <div className="sat-ev">
        <div className="sat-pair">
          {[e.before, e.after].map((p, k) => (
            <figure key={k}>{p ? <img src={satPicUrl(lon, lat, e.zoom, p.src, S)} alt={p.label} loading="lazy" width={S} height={S} />
              : <div className="sat-nopic small muted">No clear picture</div>}
              <figcaption className="small muted">{k === 0 ? "Before" : "After"}{p ? `: ${p.label}` : ""}</figcaption></figure>))}
        </div>
        {e.notes.map((x) => <p key={x} className="small muted" style={{ margin: 0 }}>{x}</p>)}
      </div>);
  }
  const pts = e.kind === "track" ? e.track : [];
  const line = pts.map((p) => px(p[0], p[1], e.centre, e.zoom, S).map((v) => v.toFixed(1)).join(",")).join(" ");
  return (
    <div className="sat-ev">
      <div className="sat-track">
        <img src={satPicUrl(e.centre[0], e.centre[1], e.zoom, e.bg.src, S)} alt="" loading="lazy" width={S} height={S} />
        <svg viewBox={`0 0 ${S} ${S}`} aria-hidden>
          {e.kind === "track" && <>
            {line && <polyline points={line} fill="none" stroke="#fff" strokeWidth={4} opacity={0.6} />}
            {line && <polyline points={line} fill="none" stroke="#c92a2a" strokeWidth={2} />}
            {e.again && (() => { const a = px(e.last[0], e.last[1], e.centre, e.zoom, S), b = px(e.again[0], e.again[1], e.centre, e.zoom, S);
              return <><line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} stroke="#c92a2a" strokeWidth={2} strokeDasharray="5 4" />
                <circle cx={b[0]} cy={b[1]} r={5} fill="#fff" stroke="#c92a2a" strokeWidth={2} /></>; })()}
            {(() => { const a = px(e.last[0], e.last[1], e.centre, e.zoom, S); return <circle cx={a[0]} cy={a[1]} r={6} fill="#c92a2a" stroke="#fff" strokeWidth={2} />; })()}
          </>}
          {e.kind === "points" && e.points.map((p) => { const a = px(p.lon, p.lat, e.centre, e.zoom, S);
            return <g key={p.n}><circle cx={a[0]} cy={a[1]} r={8} fill="#c92a2a" stroke="#fff" strokeWidth={2} />
              <text x={a[0]} y={a[1] + 4} textAnchor="middle" fontSize={10} fontWeight={600} fill="#fff">{p.n}</text></g>; })}
        </svg>
      </div>
      <p className="small muted" style={{ margin: 0 }}>{e.kind === "track"
        ? `Solid line: its saved track. Red dot: last heard.${e.again ? " Dashed to the white dot: where it was heard again." : " Not heard again yet."} ${e.bg.label}.`
        : `Where each ship was last heard (numbers as in the list above). ${e.bg.label}.`}</p>
    </div>);
}

const VERDICT: Record<string, string> = { browner: "Browner than usual", greener: "Greener than usual", usual: "About usual", off_season: "Out of season" };
const STATE_CLASS: Record<string, string> = { quiet: "check-differs", new: "check-unclear", running: "check-agrees" };

// For a commodity: where it is grown (the farming regions' season so far) and the plants that make
// or burn it, with whether heat was seen at each lately (NASA FIRMS, read once a day).
function CommodityWatch({ c }: { c: SatCommodity }) {
  if (!c.regions.length && !c.plants && !c.crops) return null;
  return (
    <Grid style={{ gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 12, marginTop: 12 }}>
      {c.crops && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Crop health in the main growing countries</h3>
          {c.crops.length ? (
            <table className="summary-table small"><thead><tr><th>Country</th><th>Vegetation health</th><th>A year before</th><th>Provinces under stress</th></tr></thead>
              <tbody>{[...c.crops].sort((a, b) => a.vhi - b.vhi).map((r) => (
                <tr key={r.country}><td><Link href={`/entity/${r.country}`}>{r.country}</Link></td>
                  <td className={r.vhi < 40 ? "check-differs" : r.vhi > 60 ? "check-agrees" : ""}>{r.vhi} <span className="muted">{r.words}</span></td>
                  <td>{r.year_before ?? ""}</td>
                  <td>{r.stressed_share}% of {r.provinces}{r.stressed.length ? <span className="muted"> ({r.stressed.slice(0, 3).map((x) => x.name).join(", ")})</span> : null}</td></tr>))}
              </tbody></table>) : <p className="small muted">Read once a week while the app runs; the first reading takes a while (each province is asked a second apart).</p>}
          <p className="caption">NOAA&apos;s Vegetation Health Index for the week, over each crop&apos;s land only: 50 is a usual week for the time of year, under 40 is stress from drought or heat,
            over 60 is good. {c.crop_page && <a href={c.crop_page} target="_blank" rel="noreferrer">NOAA&apos;s province maps</a>} · <a href="https://www.cropmonitor.org/" target="_blank" rel="noreferrer">GEOGLAM Crop Monitor</a> (monthly expert report).</p>
        </div>)}
      {c.regions.length > 0 && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Where {c.name.toLowerCase()} is grown: the season so far</h3>
          <table className="summary-table small"><thead><tr><th>Farming region</th><th>Fields against usual</th></tr></thead>
            <tbody>{c.regions.map((r) => (
              <tr key={r.id}><td><Link href={r.href}>{r.name}</Link> <span className="muted">{r.country}</span></td>
                <td>{r.verdict ? `${VERDICT[r.verdict] ?? r.verdict}${r.diff != null ? ` (${r.diff > 0 ? "+" : ""}${r.diff.toFixed(2)})` : ""}` : <span className="muted">Not read yet</span>}</td></tr>))}
            </tbody></table>
          <p className="caption">Twelve sample fields per region from Sentinel-2, against the same weeks of past years. A browner season shows up months later in output and prices.</p>
        </div>)}
      {c.plants && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Are the plants running?</h3>
          {c.plants.days_kept < 5 ? (
            <p className="small muted">Heat at the plants is read once a day while the app runs ({c.plants.days_kept} day{c.plants.days_kept === 1 ? "" : "s"} so far).
              Each plant needs a few weeks before &quot;gone quiet&quot; means anything.</p>) : null}
          {c.plants.rows.length ? (
            <div className="scroll" style={{ maxHeight: 360 }}><table className="summary-table small">
              <thead><tr><th>Plant</th><th>Size</th><th>Lately</th><th>Usually hot</th><th>Heat last seen</th></tr></thead>
              <tbody>{c.plants.rows.map((p) => (
                <tr key={p.id}><td><Link href={`/?at=${p.lon},${p.lat},12&show=fires_week`}>{p.name}</Link> <span className="muted">{p.kind}{p.country ? `, ${p.country}` : ""}</span></td>
                  <td>{p.size ? `${Math.round(p.size).toLocaleString()}${p.kind.includes("power") ? " MW" : ""}` : ""}</td>
                  <td className={STATE_CLASS[p.state] ?? "muted"}>{PLANT_STATE[p.state]}{p.recent_days ? ` (${p.hot_recent} of ${p.recent_days} days)` : ""}</td>
                  <td>{p.usual != null ? `${Math.round(p.usual * 100)}% of days` : ""}</td>
                  <td>{p.last_hot ?? ""}</td></tr>))}
              </tbody></table></div>) : <p className="small muted">No {c.name.toLowerCase()} plants on the map yet (a refresh loads them).</p>}
          <p className="caption">Hot spots from NASA FIRMS (VIIRS, about 375 m) within 1.5 km of each plant. Cloud hides heat, and plants without flares may never show any,
            so only a change against a plant&apos;s own usual counts. Steel mills and smelters are not on the map yet.</p>
        </div>)}
    </Grid>
  );
}
