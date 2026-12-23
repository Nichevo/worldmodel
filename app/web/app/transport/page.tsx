"use client";

import Grid from "@/components/Grid";
import SideTabs from "@/components/SideTabs";
import { TRANSPORT_VIEWS } from "@/lib/views";
import AirFarView from "@/components/maps/AirFar";
import Link from "next/link";
import WhatIfView from "@/components/WhatIfView";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import CountryChoice from "@/components/CountryChoice";
import EChart from "@/components/EChart";
import IndicatorSet from "@/components/IndicatorSet";
import NatureEvents from "@/components/NatureEvents";
import TransportCard, { AccidentList } from "@/components/TransportCard";
import WorldMap from "@/components/WorldMapLazy";
import { RoutesTable } from "@/components/Routes";
import CongestionView from "@/components/Congestion";
import BusiestAirports from "@/components/BusiestAirports";
import { GoodsView } from "@/components/GoodsByPort";
import ShockExplorer from "@/components/ShockExplorer";
import { BiggestHits, Patterns, PressureMapWeeks, PressureView } from "@/components/PortPressure";
import { CausesCard, StrikeWatchView } from "@/components/PortCauses";
import { RiskWatchCard } from "@/components/RiskWatch";
import { ChokeBars, HeadStrip, PortMultiples, useKeys } from "@/components/PageLook";
import { api, type ChokepointSeries, type HeadTileData, type TransportPage } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { compact } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { useSettings } from "@/lib/settings";

// Transport and trade routes: sea (ports, chokepoints, lanes), air, rail and rivers, the
// networks under it all (undersea cables, pipelines), accidents, and one country.

type Tab = "sea" | "pressure" | "strikes" | "goods" | "air" | "routes" | "far" | "congestion" | "rivers" | "rail" | "networks" | "whatif" | "accidents" | "country";
const TABS: [Tab, string][] = [["sea", "Sea"], ["pressure", "Port pressure"], ["strikes", "Strike watch"], ["goods", "Goods by port"], ["air", "Air"], ["routes", "Routes flown"], ["far", "How far by air"], ["congestion", "Congestion"], ["rivers", "Rivers and canals"], ["rail", "Rail"], ["networks", "Cables and pipelines"], ["whatif", "What if it's cut"],
  ["accidents", "Accidents"], ["country", "One country"]];
const INTRO: Record<Exclude<Tab, "country">, string> = {
  sea: "About 80% of world trade by volume goes by sea, and much of it through a few straits and canals. When one is blocked (the Ever Given in Suez in 2021, Houthi attacks in the Red Sea from late 2023, drought at Panama in 2023) ships take weeks longer and freight costs jump everywhere.",
  pressure: "How busy each port and strait is against its own normal for that time of year, week by week since 2019 (IMF PortWatch ship calls from satellite tracking). Storms, quakes, strikes and wars show as dips; the backlog is the ships that did not come, and recovery is when calls get back to 90% of normal. PortWatch has no queue or waiting times, so time in port comes from UNCTAD (yearly, by country).",
  strikes: "When port workers' agreements run out, and how likely a strike or lockout is. Port strikes are rarer than storms but cost far more: the 2024 US East and Gulf Coast strike stopped three days of calls at 14 ports, and British Columbia's 13-day strike in 2023 held up about C$10 billion of trade by one business group's estimate. Most come when an agreement has run out and bargaining has stalled, so the end dates give fair warning.",
  goods: "What goes in and out of each port: the kinds of goods and the countries they come from or go to, from national statistics. New Zealand (Stats NZ, monthly, value and tonnes, sea ports and airports), Europe's main ports (Eurostat, quarterly tonnes by type of cargo), the UK's major ports (Department for Transport, yearly), US ports (Census Bureau, monthly, by ship) and Australia's ten biggest ports (BITRE, yearly totals only).",
  air: "Air carries few goods by weight but about a third of world trade by value, and most long trips by people. Passengers and freight by country, and the busiest airports where their figures are stored.",
  routes: "Every route flown between airports, from OpenSky's list of every flight its receivers heard (asked once a day for the day before, kept two years). Lines are thicker for more flights a day; click an airport to see where its flights go, or a route for its airlines, planes and how it has changed. The table lists the busiest routes, or country pairs, against the weeks before or a year ago.",
  far: "How long it takes to fly from one airport to everywhere else, using only the routes actually flown in the last days (OpenSky's list of every flight, the same as Routes flown). The quickest way is found change by change, with flying time plus half an hour per flight and a set time for each change of plane.",
  congestion: "How busy the airports, roads and railways are. Airports: flights by local hour against published limits, curfews and slot levels (counted daily from OpenSky), gates and stands, and delays (EUROCONTROL in Europe, the FAA now in the US). Roads: counting sites against their normal (New Zealand, England, New South Wales) and live traffic (TomTom, with a free key, not saved). Trains: where each train is now and how late (Auckland, Wellington, Sydney), with lateness by line built up from saved positions.",
  rivers: "Rivers and canals still carry much of the freight of Europe, the United States and China. The map shows rivers by size, whole river basins (click one for the countries in it and roughly how many people live there) and the waterways ships use.",
  whatif: "Pick a strait or canal, an undersea cable or a pipeline and see which countries lean on it most. For a chokepoint, each country's goods trade on routes through it (from rough two-sided routes in contract whatif.yaml and CEPII BACI trade by partner); for a cable or pipeline, how many others each country it reaches has left. Rough figures, to show who would feel a cut first.",
  rail: "Railways carry much of the freight across North America, Russia, China and Australia, and most trips between cities in Europe and East Asia. The map shows the main intercity and freight lines (Natural Earth); city metro lines are on the main Map under People and places. In Australia, the Freight trains layer shows how many freight trains used each stretch of the interstate network in a year and what they carried (National Freight Data Hub).",
  networks: "Almost all traffic between continents goes through about 600 undersea cables; gas and oil move through pipelines that cross many borders. Click a cable or pipeline on the map to outline every country it reaches.",
  accidents: "Air, sea and rail accidents (from Wikidata; New Zealand's TAIC inquiries where saved) and road deaths per person. Settings > Transport sets how many deaths an accident needs to be listed.",
};
const MAP_LAYERS: Record<string, string[]> = {
  sea: ["shipping_lanes", "chokepoints", "ports"], pressure: ["port_pressure"], strikes: [], goods: [], congestion: [], air: ["airports"], routes: ["routes_flown"], far: [], rivers: ["basins", "rivers", "waterways"], rail: ["railways", "rail_freight"], whatif: [],
  networks: ["cables", "cable_landings", "gas_pipelines", "oil_pipelines", "lng_terminals"], accidents: [],
};

function ChokepointChart({ id, name }: { id: string; name: string }) {
  const [d, setD] = useState<ChokepointSeries | null>(null);
  useEffect(() => { setD(null); api.chokepoint(id).then(setD).catch(() => setD(null)); }, [id]);
  if (!d) return <p className="small muted">Loading {name}…</p>;
  if (!d.points.length) return <p className="small muted">No daily figures stored for {name}.</p>;
  const series = (key: "transits" | "tankers" | "container" | "dry_bulk" | "cargo", label: string, color: string, width = 1.2) => ({
    type: "line" as const, name: label, showSymbol: false, data: d.points.map((p) => [p.week, p[key]]), lineStyle: { width, color }, itemStyle: { color } });
  return (
    <>
      <EChart height={300} label={`Ships through ${name}`} option={() => ({
        tooltip: { trigger: "axis" }, legend: { textStyle: { color: cssVar("--ink-2") } },
        grid: { left: 48, right: 16, top: 36, bottom: 64 },
        xAxis: { type: "time", axisLabel: { color: cssVar("--ink-2") } },
        yAxis: { type: "value", name: "ships a day", axisLabel: { color: cssVar("--ink-2") }, splitLine: { lineStyle: { color: cssVar("--border") } } },
        dataZoom: [{ type: "slider", bottom: 8, height: 18 }, { type: "inside", zoomOnMouseWheel: "shift" }],
        series: [series("transits", "All ships", cssVar("--series-1"), 2), series("container", "Container", cssVar("--series-2")),
          series("tankers", "Tankers", cssVar("--series-6")), series("dry_bulk", "Dry bulk", cssVar("--series-3")), series("cargo", "General cargo", cssVar("--series-5"))],
      })} />
      <p className="caption">Weekly averages of ships a day (IMF PortWatch, from satellite tracking). On its shores: {d.depends.map((c) => c.name).join(", ") || "not listed"}.
        A fall of 40% or more against the same months of the two years before is listed as an event.</p>
    </>
  );
}

function TransportView() {
  const router = useRouter();
  const params = useSearchParams();
  const settings = useSettings();
  // "land" was the old combined Rivers and rail tab; old links open Rivers and canals.
  const [tab, setTab] = useState<Tab>(params.get("tab") === "land" ? "rivers" : (params.get("tab") as Tab) || "sea");
  // The menu's direct links change only the address, so follow it.
  const urlTab = params.get("tab");
  useEffect(() => { if (urlTab && (urlTab === "land" || TABS.some(([t]) => t === urlTab))) setTab((urlTab === "land" ? "rivers" : urlTab) as Tab); }, [urlTab]); // eslint-disable-line react-hooks/exhaustive-deps
  const [country, setCountry] = useState(params.get("country") ?? "NZL");
  const [p, setP] = useState<TransportPage | null>(null);
  const [choke, setChoke] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const home = useKeys().split(",")[0] || "NZL";
  const [heads, setHeads] = useState<HeadTileData[] | null>(null);
  const [homeName, setHomeName] = useState(home);
  useEffect(() => { api.transportHeads(home).then(setHeads).catch(() => setHeads(null)); }, [home]);
  useEffect(() => { api.entities().then((l) => setHomeName(l.find((e) => e.entity_id === home)?.short_name ?? home)).catch(() => {}); }, [home]);
  useEffect(() => {
    api.transport().then((d) => { setP(d); setChoke((c) => c ?? d.chokepoints[0]?.id ?? null); }).catch((e) => setError(String(e.message || e)));
    logHistory({ kind: "page", title: "Transport", url: "/transport", detail: "page" });
  }, []);
  const go = (t: Tab) => { setTab(t); router.replace(`/transport?tab=${t}${t === "country" ? `&country=${country}` : ""}`, { scroll: false }); };
  if (error) return <p className="error">{error}</p>;
  if (!p) return <p className="muted">Loading…</p>;
  const loaded = (ids: string[]) => ids.filter((i) => p.loaded[i]).length;
  const notLoaded = <p>Nothing stored for this yet. It comes with <code>.\refresh.bat</code> (switches in <Link href="/settings#transport">Settings: Transport</Link>);
    files saved by hand are listed on <Link href="/data">Data status</Link>.</p>;
  const ids = tab === "networks" || tab === "whatif" || tab === "country" || tab === "pressure" || tab === "strikes" || tab === "goods" || tab === "congestion" || tab === "routes" || tab === "far" ? [] : p.tabs[tab === "accidents" ? "safety" : tab] ?? [];
  const cp = p.chokepoints.find((c) => c.id === choke);
  return (
    <Grid className="sector-page">
      <div className="title-row"><h1>Transport and trade routes</h1>
        <AskButton title={`Transport: ${TABS.find((t) => t[0] === tab)?.[1]}`} parts={async () => [
          { key: "description", kind: "description", label: "What this tab shows", text: tab === "country" ? `Transport in ${country}` : INTRO[tab] },
          { key: "chokepoints", kind: "data", label: "Chokepoints, ships a day (last 30 days, change on a year before)",
            text: p.chokepoints.map((c) => `${c.name}: ${c.now ?? "?"} (${c.change != null ? `${c.change > 0 ? "+" : ""}${c.change}%` : "?"})`).join("\n") },
          { key: "events", kind: "events", label: "Cuts and blockages", text: p.infrastructure.map((e) => `${e.start_date?.slice(0, 7)} ${e.title}`).join("\n") },
        ]} /></div>
      <HeadStrip heads={heads} onGo={(t) => go(t as Tab)} />
      <SideTabs page={TRANSPORT_VIEWS} tab={tab} onPick={(t) => go(t as Tab)}>
      {tab === "country" ? (
        <>
          <div className="chips-row small"><CountryChoice value={country} onChange={(c) => { setCountry(c); router.replace(`/transport?tab=country&country=${c}`, { scroll: false }); }} /></div>
          <TransportCard entity={country} name={country} showLink={false} />
        </>
      ) : (
        <>
          <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{INTRO[tab]}</p>
          {MAP_LAYERS[tab].length ? (
            <div className="card">
              {tab === "pressure" ? <PressureMapWeeks /> : null}
              <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} hideScale layers={MAP_LAYERS[tab]} onPick={() => {}} /></div>
              <p className="caption">{loaded(MAP_LAYERS[tab]) || tab === "rivers" || tab === "networks" || tab === "routes" ? "" : tab === "rail"
                  ? "No railway lines are stored yet: run .\\refresh.bat (Settings > Transport > Railways must be ticked). "
                  : "These layers are not loaded yet: a refresh fetches them. "}
                Hover for names; zoom in for {tab === "rail" ? "branch lines" : tab === "routes" ? "smaller airports" : "smaller rivers and ports"}. The same layers are on the main <Link href="/">Map</Link> under Layers &gt; Transport and trade,
                with planes and ships now.</p>
            </div>
          ) : null}
          {tab === "sea" && settings.risk_watch ? <RiskWatchCard kind="chokepoint" /> : null}
          {tab === "sea" ? (
            <Grid className="two">
              {p.chokepoints.length ? <ChokeBars rows={p.chokepoints} finding={p.choke_finding ?? ""} picked={choke} onPick={setChoke} />
                : <div className="card"><h3>Chokepoints</h3>{notLoaded}</div>}
              <div className="card"><h3>{cp ? `Ships through ${cp.name}` : "Ships through a chokepoint"}</h3>{cp ? <ChokepointChart id={cp.id} name={cp.name} /> : notLoaded}</div>
              <PortMultiples entity={home} name={homeName} />
              <div className="card"><h3>Busiest ports</h3>
                {p.ports.length ? <table className="small"><thead><tr><th>Port</th><th className="num">Ship calls</th><th className="num">Tonnes in</th><th className="num">Tonnes out</th></tr></thead>
                  <tbody>{p.ports.map((r) => (
                    <tr key={r.port_id}><td>{r.name} {r.entity_id ? <Link className="muted" href={`/entity/${r.entity_id}`}>{r.entity_id}</Link> : null}</td>
                      <td className="num">{r.calls.toLocaleString()}</td><td className="num">{r.import_t ? compact(r.import_t) : ""}</td>
                      <td className="num">{r.export_t ? compact(r.export_t) : ""}</td></tr>))}</tbody></table> : notLoaded}
                {p.ports[0] ? <p className="caption">{p.ports[0].year}, estimated from ship tracking (IMF PortWatch).</p> : null}
              </div>
              <div className="card"><h3>Shipping cut or blocked</h3><NatureEvents events={p.infrastructure.filter((e) => ["canal", "shipping", "port", "chokepoint"].includes(e.subkind ?? ""))} />
                <p className="caption">Hand-checked events and falls PortWatch shows; they also show on charts and the Events page (kind: infrastructure).</p></div>
            </Grid>
          ) : null}
          {tab === "pressure" ? (
            <>
              {settings.risk_watch ? <RiskWatchCard kind="port" /> : null}
              <PressureView initial={params.get("place") ?? undefined} />
              <CausesCard focus={params.get("place")?.startsWith("port:") ? params.get("place")!.slice(5) : undefined} />
              <BiggestHits />
              <Patterns />
              <ShockExplorer groups={["trade"]} area="supply" />
            </>
          ) : null}
          {tab === "congestion" ? <CongestionView part={params.get("part") ?? undefined} airport={params.get("airport") ?? undefined}
            site={params.get("site") ?? undefined} feed={params.get("feed") ?? undefined} /> : null}
          {tab === "routes" ? <RoutesTable /> : null}
          {tab === "far" ? <AirFarView /> : null}
          {tab === "strikes" ? (settings.strike_watch ? <StrikeWatchView />
            : <div className="card"><p className="small">Strike watch is off in <Link href="/settings">Settings</Link> &gt; Transport.</p></div>) : null}
          {tab === "goods" ? <GoodsView initial={params.get("port") ?? undefined} /> : null}
          {tab === "air" ? <BusiestAirports /> : null}
          {tab === "networks" ? (
            <div className="card"><h3>Cables and pipelines cut</h3><NatureEvents events={p.infrastructure.filter((e) => ["cable", "power_cable", "pipeline", "oil", "gas"].includes(e.subkind ?? ""))} />
              <p className="caption">Loaded: {p.loaded.cables ?? 0} cables, {p.loaded.gas_pipelines ?? 0} gas and {p.loaded.oil_pipelines ?? 0} oil pipeline routes,
                {" "}{p.loaded.lng_terminals ?? 0} LNG terminals. Pipelines come from Global Energy Monitor&apos;s files saved by hand (see Data status).</p></div>
          ) : null}
          {tab === "whatif" ? <WhatIfView initialKind={params.get("kind") ?? undefined} initialId={params.get("id") ?? undefined} /> : null}
          {tab === "accidents" ? (
            <div className="card"><h3>Air, sea and rail accidents ({p.min_deaths}+ deaths)</h3><AccidentList rows={p.accidents} limit={300} /></div>
          ) : null}
          {ids.length || !["networks", "whatif", "pressure", "strikes", "goods", "congestion", "far"].includes(tab) ? <IndicatorSet ids={ids} empty={notLoaded} /> : null}
        </>
      )}
      </SideTabs>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><TransportView /></Suspense>;
}
