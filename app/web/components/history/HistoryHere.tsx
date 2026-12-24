"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import CardAsk from "@/components/CardAsk";
import { YearEventTools } from "@/components/long/YearEvents";
import type { HerePlace, LongHere } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { compact } from "@/lib/format";
import { hueColor, kindColor, KIND_WORD, yl } from "@/lib/long";
import { HISTORIC_COLOURS, HISTORIC_RUIN, HISTORIC_WORDS } from "@/lib/layers";
import { saveSettings, useSettings } from "@/lib/settings";
import { LEVEL_COLORS } from "@/lib/weapons";
import { ohmInView, ohmSpan, type OhmInView } from "@/lib/ohm";

const TABS = [
  ["overview", "Overview"], ["rulers", "Who ruled"], ["weapons", "Weapons"], ["forts", "Castles and forts"], ["visit", "Visit today"],
  ["land", "Land and treaties"], ["faith", "Faith"], ["people", "People"], ["events", "Events"], ["more", "Read more"],
] as const;
type Tab = (typeof TABS)[number][0];
const wiki = (t: string | null | undefined) => (t ? (t.startsWith("http") ? t : `https://en.wikipedia.org/wiki/${t}`) : null);

// The History here card on a map in history mode: what the part of the world in view was like
// in the year shown, from every history dataset, with pictures, places still there to visit and
// links to read more. It sums up the whole view; a click on the map opens that thing's own popup.
export default function HistoryHere({ here, loading, error, year, map }: {
  here: LongHere | null; loading: boolean; error: string | null; year: number; map: maplibregl.Map | null;
}) {
  const s = useSettings();
  const open = s.history_here !== false;
  const tab = (TABS.some(([id]) => id === s.history_here_tab) ? s.history_here_tab : "overview") as Tab;
  const setTab = (t: Tab) => saveSettings({ history_here_tab: t }).catch(() => {});
  const fly = (lon: number | null, lat: number | null, zoom = 13) => {
    if (map && lon !== null && lat !== null) map.flyTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), zoom), duration: 1200 });
  };
  if (!open) {
    return <button className="hist-here-tab" onClick={() => saveSettings({ history_here: true }).catch(() => {})}
      title="What the part of the world in view was like then">History here</button>;
  }
  const stale = !!here && here.year !== year;
  return (
    <aside className="hist-here" aria-label="History here">
      <div className="hist-here-head">
        <h3>History here <span className="hist-y">{yl(year)}</span></h3>
        {here && <CardAsk onAsk={() => openAsk({ title: `History here, ${yl(here.year)}`, parts: askParts(here) })} />}
        <button className="small" onClick={() => saveSettings({ history_here: false }).catch(() => {})} title="Fold the card to a tab">Fold</button>
      </div>
      <div className="hist-sub small muted">
        {here ? <>{here.wide ? "The whole view" : "The area in view"} · {here.era.name}</> : "The area in view"}
        {(loading || (stale && !error)) && <> · updating…</>}
      </div>
      <div className="hist-tabs" role="tablist">
        {TABS.map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? "on" : ""} onClick={() => setTab(id)}>{label}</button>
        ))}
      </div>
      <div className="hist-body">
        {error && !here && <p className="error small">History here could not be read: {error}</p>}
        {error && here && <p className="error small">The area now in view could not be read ({error}). Below is still {yl(here.year)} for
          the area read before: move the map or the year to try again.</p>}
        {!here && !error && <p className="small muted">Reading what was here…</p>}
        {here && tab === "overview" && <Overview h={here} map={map} />}
        {here && tab === "rulers" && <Rulers h={here} />}
        {here && tab === "weapons" && <Weapons h={here} fly={fly} />}
        {here && tab === "forts" && <Forts h={here} fly={fly} />}
        {here && tab === "visit" && <Visit h={here} fly={fly} />}
        {here && tab === "land" && <Land h={here} />}
        {here && tab === "faith" && <Faith h={here} />}
        {here && tab === "people" && <People h={here} />}
        {here && tab === "events" && <Events h={here} fly={fly} />}
        {here && tab === "more" && <More h={here} />}
      </div>
    </aside>
  );
}

function askParts(h: LongHere) {
  return [
    { key: "description", kind: "description" as const, label: "What this is", text: `The part of the world in view in ${yl(h.year)} (${h.era.name}), from the app's history data.` },
    { key: "states", kind: "data" as const, label: "States in view", text: h.states.map((s) => `${s.name}${s.ruler ? ` (ruler ${s.ruler.name})` : ""}${s.weapons ? `, ${s.weapons.name}` : ""}`).join("; ") || "none recorded" },
    { key: "places", kind: "data" as const, label: "Strongholds", text: h.places.loaded ? `${h.places.standing} standing, ${h.places.ruins} ruins; best known: ${(h.places.best ?? []).map((p) => p.name).join(", ")}` : "not loaded" },
    { key: "events", kind: "data" as const, label: `Events within ${h.window} years`, text: h.events.slice(0, 25).map((e) => `${e.when}: ${e.title}`).join("; ") },
  ];
}

function Tile({ k, v, s }: { k: string; v: React.ReactNode; s?: React.ReactNode }) {
  return <div className="hist-tile"><div className="k">{k}</div><div className="v">{v}</div>{s ? <div className="s">{s}</div> : null}</div>;
}

function Overview({ h, map }: { h: LongHere; map: maplibregl.Map | null }) {
  const big = h.states[0];
  const lv = h.weapons.levels[0] ?? (h.weapons.estimate ? { ...h.weapons.estimate, states: 0 } : null);
  const p = h.places;
  const near = h.events[0];
  const line = h.states.length
    ? `In ${yl(h.year)}, ${h.states_total} state${h.states_total === 1 ? "" : "s"} reach into this view${big ? ` and the ${big.name.replace(/^the /i, "")} is the biggest` : ""}.`
      + (lv ? ` Most armies fight with ${lv.name.toLowerCase()}.` : "")
    : `No state is recorded in view in ${yl(h.year)}: the borders source draws states only, so the card leans on places, events and stories here.`;
  return (
    <>
      <p className="hist-callout">{line}{p.loaded && p.standing !== undefined ? ` ${p.standing.toLocaleString("en")} castles, forts, palaces and pā stand${p.ruins ? `, and ${p.ruins.toLocaleString("en")} are ruins` : ""}.` : ""}</p>
      <div className="hist-tiles">
        <Tile k="Era" v={h.era.name} s={`${yl(h.era.from)} to ${yl(Math.min(h.era.to, 2024))}`} />
        <Tile k="States in view" v={h.states_total || "none recorded"} s={big ? `Biggest: ${big.name}` : undefined} />
        <Tile k="Weapons then" v={lv?.name ?? "not known"} s={h.weapons.levels.length ? `${h.weapons.levels[0].states} of ${h.states_total} states` : h.weapons.estimate ? "the region's estimate" : undefined} />
        <Tile k="Strongholds standing" v={p.loaded ? (p.standing ?? 0).toLocaleString("en") : "not loaded"} s={p.ruins ? `${p.ruins.toLocaleString("en")} ruins` : undefined} />
        <Tile k={`Events ± ${h.window} yrs`} v={h.events.length} s={near?.title} />
        <Tile k="People (today's countries)" v={h.people.total ? compact(h.people.total) : "no figure"} s="long-run estimates" />
      </div>
      {(p.visit?.length ?? 0) > 0 && (
        <div>
          <h4>Still there to visit</h4>
          <div className="hist-thumbs">
            {p.visit!.slice(0, 3).map((v) => (
              <a key={v.id} href={wiki(v.wiki) ?? v.nz ?? "#"} target="_blank" rel="noreferrer" title={v.name}>
                <Photo src={v.img} alt={v.name} word={v.kind_word} />
                <span>{v.name}</span>
              </a>
            ))}
          </div>
        </div>
      )}
      <OhmHere map={map} year={h.year} />
      <p className="small muted">This card sums up the whole view; zoom or pan and it follows. Click a state, dot or ring on the map for its own popup.</p>
    </>
  );
}

// The states OpenHistoricalMap draws in view (read from the map's own names once it settles), with exact dates.
function OhmHere({ map, year }: { map: maplibregl.Map | null; year: number }) {
  const [rows, setRows] = useState<OhmInView[]>([]);
  useEffect(() => {
    if (!map) return;
    const read = () => setRows(ohmInView(map));
    read();
    map.on("idle", read);
    return () => { map.off("idle", read); };
  }, [map, year]);
  if (!rows.length) return null;
  return (
    <div>
      <h4>Borders in view (OpenHistoricalMap)</h4>
      <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
        {rows.map((r) => (
          <li key={r.id}><a href={`https://www.openhistoricalmap.org/relation/${r.id}`} target="_blank" rel="noreferrer">{r.name}</a>
            <span className="muted"> {ohmSpan(r.start, r.end)}{r.kind ? ` · ${r.kind}` : ""}</span></li>
        ))}
      </ul>
    </div>
  );
}

function LifeBar({ from, to, year, hue }: { from: number | null; to: number | null; year: number; hue: number }) {
  if (from === null || to === null) return null;
  const a = -3400, b = 2024, X = (y: number) => ((y - a) / (b - a)) * 300;
  return (
    <svg className="hist-life" viewBox="0 0 300 8" aria-hidden="true">
      <rect x={0} y={3} width={300} height={2} className="hist-track" />
      <rect x={X(from)} y={1} width={Math.max(2, X(Math.min(to, b)) - X(from))} height={6} rx={2} fill={hueColor(hue)} />
      <line x1={X(year)} x2={X(year)} y1={0} y2={8} className="hist-now" />
    </svg>
  );
}

function Rulers({ h }: { h: LongHere }) {
  if (!h.states.length) return <p className="small">No state is recorded in view in {yl(h.year)}. Seshat&apos;s Cliopatria draws states and empires only
    {h.region === "aotearoa" || h.region === "pacific" ? " (for the Pacific from the 1870s)" : ""}; the Events and Read more tabs have what happened here.</p>;
  return (
    <>
      <div className="hist-rows">
        {h.states.map((st) => (
          <div key={st.name} className="hist-state">
            <div className="hist-row3">
              <i className="hist-sw" style={{ background: hueColor(st.hue) }} />
              <span>{st.power ? <Link href={`/long/empire/${st.power}`}><b>{st.name}</b></Link> : <b>{st.name}</b>}
                <br /><span className="muted small">{st.ruler ? <>{st.ruler.url ? <a href={st.ruler.url} target="_blank" rel="noreferrer">{st.ruler.name}</a> : st.ruler.name}{st.ruler.post ? `, ${st.ruler.post}` : ""} ({st.ruler.when})</> : "ruler not recorded"}</span></span>
              <span className="muted small num">{st.from !== null ? `${yl(st.from)}–${yl(st.to)}` : ""}</span>
            </div>
            <LifeBar from={st.from} to={st.to} year={h.year} hue={st.hue} />
          </div>
        ))}
      </div>
      {h.states_total > h.states.length && <p className="small muted">And {h.states_total - h.states.length} smaller ones.</p>}
      <p className="small muted">States from Seshat&apos;s Cliopatria, rulers from Wikidata. Bars: each state&apos;s life over 5,400 years; the line is {yl(h.year)}.
        {" "}<Link href="/long?tab=ruled">Who ruled where</Link> · <Link href="/long?tab=empires">Age of empires</Link></p>
    </>
  );
}

type Fly = (lon: number | null, lat: number | null, zoom?: number) => void;

function Weapons({ h, fly }: { h: LongHere; fly: Fly }) {
  const w = h.weapons;
  return (
    <>
      <h4>What armies here had in {yl(h.year)}</h4>
      <div className="hist-rows">
        {w.levels.length ? w.levels.map((l) => (
          <div key={l.level} className="hist-row3" title={l.note ?? ""}>
            <i className="hist-sw" style={{ background: LEVEL_COLORS[l.level] }} /><span>{l.name}</span><span className="num">{l.states} state{l.states === 1 ? "" : "s"}</span>
          </div>
        )) : w.estimate ? (
          <div className="hist-row3"><i className="hist-sw" style={{ background: LEVEL_COLORS[w.estimate.level] }} />
            <span>{w.estimate.name} <span className="muted small">(the region&apos;s estimate)</span></span><span /></div>
        ) : <p className="small muted">Not known here.</p>}
      </div>
      <h4>Newest weapons here by then</h4>
      <div className="hist-chips">
        {w.newest.map((x) => <a key={x.id} className="chip small" href={wiki(x.wiki) ?? "#"} target="_blank" rel="noreferrer" title={x.what ?? ""}>
          {x.name} <span className="muted">{yl(x.here ?? x.year)}</span></a>)}
      </div>
      {w.next.length > 0 && <p className="small muted">Coming next: {w.next.map((x) => `${x.name} (${yl(x.here ?? x.year)})`).join(", ")}</p>}
      <h4>Battles where a weapon made the difference</h4>
      {w.battles.length ? (
        <div className="hist-rows">
          {w.battles.map((b) => (
            <div key={b.id} className="hist-row3">
              <i className="hist-sw ring" style={{ borderColor: LEVEL_COLORS[4] }} />
              <span><button className="link" onClick={() => fly(b.lon, b.lat, 7)}>{b.name}</button>{b.wiki && <> · <a href={wiki(b.wiki)!} target="_blank" rel="noreferrer">Wikipedia</a></>}
                <br /><span className="muted small">{b.what}</span></span>
              <span className="muted small num">{yl(b.year)}</span>
            </div>
          ))}
        </div>
      ) : <p className="small muted">None in view within 150 years of {yl(h.year)}.</p>}
      <p className="small">Colour states by <b>Weapons then</b> on the toolbar to see them on the map. <Link href="/long?tab=weapons">The Weapons timeline</Link></p>
    </>
  );
}

// First peoples' land in view: the typed-in nations alive in the year, and the US land cessions
// (Royce) signed by then, by decade, newest first.
function Land({ h }: { h: LongHere }) {
  const l = h.land;
  if (!l) return <p className="small">This needs the newer API: run update.bat.</p>;
  const ds = l.decades ?? [];
  const most = Math.max(1, ...ds.map((d) => d.km2));
  const bw = ds.length ? 300 / ds.length : 300;
  return (
    <>
      <h4>Nations here in {yl(h.year)}</h4>
      {l.nations.length ? (
        <ul className="hist-list">
          {l.nations.map((n) => (
            <li key={n.id}>
              {wiki(n.wiki) ? <a href={wiki(n.wiki)!} target="_blank" rel="noreferrer"><b>{n.name}</b></a> : <b>{n.name}</b>}
              {" "}<span className="muted">{yl(n.from)} to {n.to >= 2000 ? "today" : yl(n.to)} · {n.family} · {n.food}</span>
              {n.note && <div className="small">{n.note}</div>}
            </li>
          ))}
        </ul>
      ) : <p className="small muted">None of the 20 nations typed into the app lived in view then. Native Land Digital&apos;s territories layer shows many more.</p>}
      {!l.loaded ? (
        <p className="small">No land cessions loaded yet: a refresh fetches the US Forest Service map (<Link href="/settings#long-history">Settings &gt; Long history</Link>).</p>
      ) : !l.in_view ? (
        <p className="small muted">No US land cessions in view: they cover the United States only, 1784 to 1894.</p>
      ) : (
        <>
          <div className="hist-tiles">
            <Tile k={`Cessions signed by ${yl(h.year)}`} v={`${(l.signed ?? 0).toLocaleString("en")} of ${(l.in_view ?? 0).toLocaleString("en")}`} />
            <Tile k="Land handed over by then" v={`${compact(l.km2 ?? 0)} km²`} />
            <Tile k="All cessions in view" v={`${compact(l.km2_all ?? 0)} km², ${l.first}-${l.last}`} />
          </div>
          {ds.length > 1 && (
            <div>
              <h4>Land handed over in view, by decade</h4>
              <svg className="hist-chart" viewBox="0 0 300 92" role="img" aria-label="Land handed over by decade">
                {ds.map((d, i) => (
                  <rect key={d.decade} x={i * bw + 0.5} y={78 - (d.km2 / most) * 70} width={Math.max(1, bw - 1)} height={(d.km2 / most) * 70}
                    fill="#b5651d" opacity={d.decade <= h.year ? 1 : 0.35}>
                    <title>{`${d.decade}s: ${d.km2.toLocaleString("en")} km²`}</title>
                  </rect>
                ))}
                <text x={0} y={90} className="hist-axis">{ds[0].decade}s</text>
                <text x={300} y={90} className="hist-axis" textAnchor="end">{ds[ds.length - 1].decade}s</text>
              </svg>
              <p className="small muted">Strong bars: signed by the year shown.</p>
            </div>
          )}
          {!!l.latest?.length && (
            <>
              <h4>Most recent by then</h4>
              <ul className="hist-list">
                {l.latest.map((c) => (
                  <li key={c.id}>
                    <b>{c.date ?? c.year}</b> {c.tribes ?? c.name} <span className="muted">· {c.km2.toLocaleString("en")} km²{c.states ? ` · ${c.states}` : ""}</span>
                    {c.treaty && /^https?:/.test(c.treaty) && <> · <a href={c.treaty} target="_blank" rel="noreferrer">treaty</a></>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
      <p className="small muted">Royce&apos;s map (1899) of land ceded to the United States; many treaties were signed under pressure or broken.
        Turn on the map layer &quot;Native land handed over&quot; to see them. <Link href="/stories/first-peoples">The story of North America&apos;s first peoples</Link></p>
    </>
  );
}

function Forts({ h, fly }: { h: LongHere; fly: Fly }) {
  const p = h.places;
  if (!p.loaded) return <p className="small">No castles or historic places loaded yet: a refresh fetches them from Wikidata and the NZ Heritage List
    (<Link href="/settings#long-history">Settings &gt; Long history</Link>).</p>;
  const cs = p.centuries ?? [];
  const most = Math.max(1, ...cs.map((c) => c.standing + c.ruins));
  const bw = cs.length ? 300 / cs.length : 300;
  const step = cs.length > 1 ? cs[1].from - cs[0].from : 100;
  return (
    <>
      <div className="hist-tiles">
        {Object.entries(p.kinds ?? {}).sort((a, b) => b[1] - a[1]).map(([k, n]) => (
          <Tile key={k} k={k === "ruin" ? "Ruins by then" : HISTORIC_WORDS[k] ?? "Historic place"} v={<><i className="hist-sw dot" style={{ background: k === "ruin" ? HISTORIC_RUIN : HISTORIC_COLOURS[k] }} /> {n.toLocaleString("en")}</>} />
        ))}
      </div>
      {cs.length > 1 && (
        <div>
          <h4>Standing in view, by {step === 50 ? "half century" : "century"}</h4>
          <svg className="hist-chart" viewBox="0 0 300 92" role="img" aria-label="Castles, forts, palaces and pā standing by century">
            {cs.map((c, i) => (
              <g key={c.from}>
                <rect x={i * bw + 0.5} y={78 - ((c.standing + c.ruins) / most) * 70} width={Math.max(1, bw - 1)} height={(c.ruins / most) * 70} fill={HISTORIC_RUIN} />
                <rect x={i * bw + 0.5} y={78 - (c.standing / most) * 70} width={Math.max(1, bw - 1)} height={(c.standing / most) * 70}
                  fill={HISTORIC_COLOURS.castle} opacity={h.year >= c.from && h.year < c.from + step ? 1 : 0.5}>
                  <title>{`${yl(c.from)}s: ${c.standing} standing, ${c.ruins} ruins`}</title>
                </rect>
              </g>
            ))}
            <text x={0} y={90} className="hist-axis">{yl(cs[0].from)}</text>
            <text x={300} y={90} className="hist-axis" textAnchor="end">2000</text>
          </svg>
          <p className="small muted">Purple: standing. Grey: ruins. Strong bar: the {step === 50 ? "half century" : "century"} shown.{p.undated ? ` ${p.undated.toLocaleString("en")} more have no known year.` : ""}</p>
        </div>
      )}
      <h4>Best known standing then</h4>
      <PlaceList places={p.best ?? []} fly={fly} />
      <p className="small muted">Zoom in to a town for each one&apos;s outline. Click a dot for photos then and now. <Link href="/long?tab=weapons">Forts by century</Link></p>
    </>
  );
}

function PlaceList({ places, fly, visit = false }: { places: HerePlace[]; fly: Fly; visit?: boolean }) {
  if (!places.length) return <p className="small muted">None in view.</p>;
  return (
    <div className="hist-places">
      {places.map((p) => (
        <div key={p.id} className="hist-place">
          {p.img ? <a href={p.img.replace(/\?width=\d+$/, "")} target="_blank" rel="noreferrer"><Photo src={p.img} alt={p.name} word={p.kind_word} colour={HISTORIC_COLOURS[p.kind]} /></a>
            : <span className="hist-noimg" style={{ borderColor: HISTORIC_COLOURS[p.kind] }}>{p.kind_word}</span>}
          <div>
            <b>{p.name}</b>
            <div className="small muted">{p.kind_word}{p.built !== null ? `, from ${yl(p.built)}` : ""}{p.ruin_then ? ", a ruin by then" : ""}
              {visit && p.today === "ruin" ? ", a ruin today" : ""}</div>
            {visit && p.visit && <div className={`small hist-visit ${p.visit.tone}`}>{p.visit.label}
              {p.visit.details.length > 0 && <span className="muted"> · {p.visit.details.map(([k, v]) => `${k}: ${v}`).join(" · ")}</span>}</div>}
            <div className="small hist-links">
              <button className="link small" onClick={() => fly(p.lon, p.lat, 15)}>Show on map</button>
              {p.wiki && <a href={wiki(p.wiki)!} target="_blank" rel="noreferrer">Wikipedia</a>}
              {p.nz && <a href={p.nz} target="_blank" rel="noreferrer">Heritage NZ</a>}
              {p.voyage && <a href={p.voyage} target="_blank" rel="noreferrer">Wikivoyage</a>}
              {p.site && <a href={p.site} target="_blank" rel="noreferrer">Website</a>}
              {visit && <a href={`https://www.openstreetmap.org/directions?route=%3B${p.lat.toFixed(5)}%2C${p.lon.toFixed(5)}`} target="_blank" rel="noreferrer">Directions</a>}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function Visit({ h, fly }: { h: LongHere; fly: Fly }) {
  const p = h.places;
  if (!p.loaded) return <p className="small">No castles or historic places loaded yet: a refresh fetches them (<Link href="/settings#long-history">Settings &gt; Long history</Link>).</p>;
  return (
    <>
      <p className="small">Places that stood here in {yl(h.year)} and are still there today, the ones the map says you can visit first, then the best known.
        {(p.visit_total ?? 0) > (p.visit?.length ?? 0) ? ` ${p.visit_total!.toLocaleString("en")} in all; zoom in for more.` : ""}</p>
      <PlaceList places={p.visit ?? []} fly={fly} visit />
      <p className="small muted">Whether you can visit comes from OpenStreetMap&apos;s tags (opening hours, fees, access) and is never guessed: &quot;Not known&quot; means
        the map doesn&apos;t say. Check opening times on the place&apos;s own website before you go. The <b>World Heritage sites</b> and <b>Most visited places</b> layers
        stay on in history mode too.</p>
    </>
  );
}

function Faith({ h }: { h: LongHere }) {
  const f = h.faith;
  return (
    <>
      {f.shares ? (
        <div>
          <h4>Shares by religion, today&apos;s countries in view</h4>
          <div className="hist-rows">
            {f.shares.slice(0, 7).map((x) => (
              <div key={x.id} className="hist-row3">
                <span className="hist-share"><i style={{ width: `${Math.min(100, x.share)}%` }} /></span>
                <span>{x.name}</span><span className="num">{x.share.toFixed(0)}%</span>
              </div>
            ))}
          </div>
          {f.used && <p className="small muted">{f.used.sources.join(" and ")}, {f.used.years[0] === f.used.years[1] ? f.used.years[0] : `${f.used.years[0]}–${f.used.years[1]}`},
            {" "}{f.used.countries} countr{f.used.countries === 1 ? "y" : "ies"} weighted by people.</p>}
        </div>
      ) : (
        <p className="hist-note small">{h.year < f.from ? `Shares by religion start in ${f.from} (Correlates of War, then Pew from 2010). Before that, this tab shows when faiths, scripts and languages began here.`
          : "No shares by religion stored for the countries in view."}</p>
      )}
      <h4>Faiths, scripts and languages begun here by {yl(h.year)}</h4>
      {f.begun.length ? (
        <div className="hist-rows">
          {f.begun.map((b) => (
            <div key={`${b.title}${b.year}`} className="hist-row3">
              <i className="hist-sw dot" style={{ background: kindColor(b.kind) }} />
              <span>{b.url ? <a href={b.url} target="_blank" rel="noreferrer">{b.title}</a> : b.title} <span className="muted small">{KIND_WORD[b.kind] ?? b.kind}</span></span>
              <span className="muted small num">{b.when}</span>
            </div>
          ))}
        </div>
      ) : <p className="small muted">None recorded in view yet.</p>}
      <p className="small"><Link href="/religion">Religion</Link> · <Link href="/languages">Languages</Link></p>
    </>
  );
}

function People({ h }: { h: LongHere }) {
  const ser = h.people.series.filter((x) => x.points.length);
  if (!ser.length) return <p className="small muted">No long-run figures for today&apos;s countries in view (their capitals need to be in view).</p>;
  const all = ser.flatMap((x) => x.points.filter((p) => p[1] > 0));
  const a = Math.max(-3400, Math.min(...all.map((p) => p[0]))), b = 2024;
  const lo = Math.log10(Math.min(...all.map((p) => p[1]))), hi = Math.log10(Math.max(...all.map((p) => p[1])));
  const X = (y: number) => 32 + ((y - a) / (b - a)) * 262, Y = (v: number) => 6 + ((hi - Math.log10(v)) / Math.max(0.01, hi - lo)) * 96;
  const ticks = [1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9].filter((t) => Math.log10(t) >= lo - 0.01 && Math.log10(t) <= hi + 0.01);
  const colour = (i: number) => `var(--series-${(i % 8) + 1})`;
  return (
    <>
      <h4>People, today&apos;s countries in view</h4>
      <svg className="hist-chart" viewBox="0 0 300 118" role="img" aria-label="Population over time, log scale">
        {ticks.map((t) => <g key={t}><line x1={32} x2={294} y1={Y(t)} y2={Y(t)} className="hist-grid" /><text x={28} y={Y(t) + 3} className="hist-axis" textAnchor="end">{compact(t)}</text></g>)}
        {ser.map((x, i) => <polyline key={x.entity_id} fill="none" stroke={colour(i)} strokeWidth={1.6}
          points={x.points.filter((p) => p[1] > 0 && p[0] >= a).map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ")} />)}
        {h.year >= a && <line x1={X(h.year)} x2={X(h.year)} y1={2} y2={104} className="hist-now" />}
        <text x={32} y={115} className="hist-axis">{yl(a)}</text><text x={294} y={115} className="hist-axis" textAnchor="end">2024</text>
      </svg>
      <div className="hist-rows">
        {ser.map((x, i) => (
          <div key={x.entity_id} className="hist-row3">
            <i className="hist-sw" style={{ background: colour(i) }} /><Link href={`/entity/${x.entity_id}`}>{x.name}</Link>
            <span className="num small">{x.population ? compact(x.population) : "no figure"}{x.gdp_per_capita ? ` · $${compact(x.gdp_per_capita)} a head` : ""}</span>
          </div>
        ))}
      </div>
      <p className="small muted">Population (HYDE, Gapminder and the UN) and GDP per person (Maddison) through Our World in Data, for today&apos;s countries with their capital in view.
        Before 1800 these are reconstructions. <Link href="/long?tab=charts">Long charts</Link></p>
    </>
  );
}

function Events({ h, fly }: { h: LongHere; fly: Fly }) {
  return (
    <>
      <YearEventTools />
      {h.events.length ? (
        <div className="hist-rows">
          {h.events.map((e) => (
            <div key={e.event_id} className="hist-row3">
              <i className="hist-sw dot" style={{ background: kindColor(e.kind) }} />
              <span><button className="link" onClick={() => fly(e.lon, e.lat, 6)}>{e.title}</button>
                {e.url && <> · <a href={e.url} target="_blank" rel="noreferrer">Wikipedia</a></>}
                <br /><span className="muted small">{KIND_WORD[e.kind] ?? e.kind}{e.place ? ` · ${e.place}` : ""}{e.deaths ? ` · about ${compact(e.deaths)} deaths` : ""}</span></span>
              <span className="muted small num">{e.when}</span>
            </div>
          ))}
        </div>
      ) : <p className="small muted">Nothing in view within {h.window} years of {yl(h.year)}. Widen Events on the year bar, or play on.</p>}
      <p className="small muted">Wikidata events with articles in enough Wikipedias (Settings &gt; Long history), NOAA&apos;s disasters and the typed-in beginnings; nearer years are stronger on the map.</p>
    </>
  );
}

function More({ h }: { h: LongHere }) {
  const m = h.more;
  return (
    <>
      {m.aotearoa && (
        <div>
          <h4>The Musket Wars and the New Zealand Wars</h4>
          <p className="small">{m.aotearoa.intro}</p>
          {m.aotearoa.events.length > 0 && <div className="hist-rows">{m.aotearoa.events.map((e) => (
            <div key={`${e.year}${e.title}`} className="hist-row3"><i className="hist-sw dot" style={{ background: LEVEL_COLORS[5] }} />
              <span>{e.wiki ? <a href={wiki(e.wiki)!} target="_blank" rel="noreferrer">{e.title}</a> : e.title}{e.what ? <><br /><span className="muted small">{e.what}</span></> : null}</span>
              <span className="muted small num">{yl(e.year)}</span></div>))}</div>}
          <p className="small"><Link href="/long?tab=weapons">The story on Weapons</Link>{m.aotearoa.links.map((l) => <span key={l.href}> · <a href={l.href} target="_blank" rel="noreferrer">{l.label}</a></span>)}</p>
        </div>
      )}
      {m.episodes.length > 0 && <div><h4>Episodes</h4>{m.episodes.map((e) => <p key={e.id} className="small"><Link href={`/episodes/${e.id}`}>{e.title}</Link> <span className="muted">{e.start}–{e.end}</span></p>)}</div>}
      {m.voyages.length > 0 && <div><h4>Voyages passing</h4>{m.voyages.map((v) => <p key={v.id} className="small"><Link href="/long?tab=voyages">{v.name}</Link> <span className="muted">{v.who ? `${v.who}, ` : ""}{yl(v.from)}–{yl(v.to)}</span></p>)}</div>}
      {m.inventions.length > 0 && <div><h4>Inventions around then</h4>{m.inventions.map((i) => <p key={i.id} className="small"><Link href="/inventions">{i.name}</Link> <span className="muted">{yl(i.year)}{i.place ? `, ${i.place}` : ""}</span>{i.wiki && <> · <a href={wiki(i.wiki)!} target="_blank" rel="noreferrer">Wikipedia</a></>}</p>)}</div>}
      <h4>Long history</h4>
      <p className="small"><Link href="/long?tab=map">World map by year</Link> · <Link href="/long?tab=empires">Age of empires</Link> · <Link href="/long?tab=ruled">Who ruled where</Link>
        {" "}· <Link href="/long?tab=thennow">Empires then and now</Link>{h.year >= 1500 && <> · <Link href="/long?tab=bigcycles">Big cycles</Link> · <Link href="/long?tab=factors">Eight factors</Link></>}
        {" "}· <Link href="/stories">Stories</Link> · <Link href="/episodes">Episodes</Link></p>
    </>
  );
}

// A place's photo, or a box with its kind when there is none or it can't be fetched (offline).
function Photo({ src, alt, word, colour }: { src?: string | null; alt: string; word: string; colour?: string }) {
  const [bad, setBad] = useState(false);
  if (!src || bad) return <span className="hist-noimg" style={colour ? { borderColor: colour } : undefined} title={alt}>{word}</span>;
  return <img src={src} alt={alt} loading="lazy" onError={() => setBad(true)} />;
}
