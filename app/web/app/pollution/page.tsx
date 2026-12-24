"use client";

import Link from "next/link";
import { Suspense, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import Grid from "@/components/Grid";
import IndicatorSet from "@/components/IndicatorSet";
import NatureEvents from "@/components/NatureEvents";
import Tabs from "@/components/Tabs";
import OneCountry from "@/components/OneCountry";
import WorldMap from "@/components/WorldMapLazy";
import { RankedCard, useKeys } from "@/components/PageLook";
import { api, type NatureEvent, type PollutionPage } from "@/lib/api";
import { logHistory } from "@/lib/history";
import { useView } from "@/lib/tab";
import { POLLUTION_VIEWS, viewLabel } from "@/lib/views";

// Pollution: the air, water and the ocean, and pollution that crosses borders (smoke,
// dust, spills down shared rivers, emissions carried in trade). One country's figures are on its own page.

type Tab = "air" | "water" | "ocean" | "borders";
const INTRO: Record<Tab, string> = {
  air: "Fine particles (PM2.5) from burning fuel, crops and forests, dust and industry are the deadliest pollution. The map below shows smoke and dust as satellites see it on a given day.",
  water: "Safe drinking water, how much household wastewater is treated before it reaches rivers and the sea, how much of the water tested is in good health, and how hard countries draw on their fresh water.",
  ocean: "Plastic reaching the sea from rivers and coasts (2019 estimates, Meijer et al.), and how much of the sea's key nature areas are protected.",
  borders: "Pollution does not stop at borders: haze from Indonesian fires over Singapore and Malaysia, Australian bushfire smoke over New Zealand, Saharan dust over the Caribbean, chemicals carried down the Rhine and the Danube, and emissions made in one country for goods used in another.",
};
// Figures shown first as where each country sits among all countries, with New Zealand's line.
const RANKED: Partial<Record<Tab, string[]>> = { air: ["pm25_exposure", "air_pollution_death_rate"], water: ["safe_drinking_water", "wastewater_treated_share"],
  ocean: ["ocean_plastic_per_capita", "protected_sea_share"] };
const SUBKINDS: Partial<Record<Tab, string[]>> = { air: ["air", "smoke", "dust"], water: ["chemical"], ocean: ["oil"] };
const GIBS_AOD = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/MODIS_Combined_Value_Added_AOD/default/{day}/GoogleMapsCompatible_Level6/{z}/{y}/{x}.png";

function SmokeMap() {
  const ago = (d: number) => new Date(Date.now() - d * 86_400_000).toISOString().slice(0, 10);
  const [day, setDay] = useState(ago(2));
  const raster = useMemo(() => ({ tiles: GIBS_AOD.replace("{day}", day), attribution: "Smoke and dust: NASA GIBS, MODIS aerosol optical depth", maxzoom: 6, over: true, opacity: 0.75 }), [day]);
  return (
    <div className="card">
      <div className="card-head"><h3>Smoke, dust and haze from space</h3>
        <label className="small">Day <input type="date" value={day} max={ago(1)} min="2002-07-04" onChange={(e) => e.target.value && setDay(e.target.value)} /></label></div>
      <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} hideScale raster={raster} onPick={() => {}} /></div>
      <p className="caption">How much sunlight smoke, dust and haze block (aerosol optical depth, NASA MODIS): yellow is light, red and brown thick. Gaps are cloud or
        the satellites&apos; gaps between passes. Try 2020-01-01 for Australian smoke reaching New Zealand, 2019-09-15 for Indonesian haze, or 2020-06-25 for Saharan dust
        over the Atlantic. Needs the internet.</p>
    </div>
  );
}

function PollutionView() {
  const [tab] = useView<Tab>(POLLUTION_VIEWS);
  const [p, setP] = useState<PollutionPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const keys = useKeys();
  useEffect(() => {
    api.pollution().then(setP).catch((e) => setError(String(e.message || e)));
    logHistory({ kind: "page", title: "Pollution", url: "/pollution", detail: "page" });
  }, []);
  if (error) return <p className="error">{error}</p>;
  if (!p) return <p className="muted">Loading…</p>;
  const events: NatureEvent[] = tab === "borders" ? p.events.filter((e) => e.entities.length > 1)
    : p.events.filter((e) => (SUBKINDS[tab] ?? []).includes(e.subkind ?? ""));
  return (
    <Grid className="sector-page">
      <div className="title-row"><h1>Pollution</h1>
        <AskButton title={`Pollution: ${viewLabel(POLLUTION_VIEWS, tab)}`} parts={async () => [
          { key: "description", kind: "description", label: "What this tab shows", text: INTRO[tab] },
          { key: "events", kind: "data", label: "Events listed", text: events.map((e) => `${e.start_date?.slice(0, 7)} ${e.title} (${e.entities.join(", ")})`).join("\n") },
        ]} />
        <OneCountry about="pollution" section="climate" card="pollution" /></div>
      <Tabs page={POLLUTION_VIEWS} tab={tab} />
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{INTRO[tab]}</p>
      {RANKED[tab]?.length ? <Grid className="two">{RANKED[tab]!.filter((i) => p.tabs[tab].includes(i)).map((i) => <RankedCard key={i} indicator={i} keys={keys} />)}</Grid> : null}
      {tab === "air" || tab === "borders" ? <SmokeMap /> : null}
      <IndicatorSet ids={p.tabs[tab]} empty={<p>Nothing stored for this tab yet. Its figures come with <code>.\refresh.bat</code> (World Bank, Our World in Data and the UN SDG database;
        switch in <Link href="/settings#nature">Settings: Nature and pollution</Link>).</p>} />
      <div className="card"><h3>{tab === "borders" ? "Pollution that crossed borders" : "Pollution disasters"}</h3><NatureEvents events={events} />
        <p className="caption">Hand-checked list with a link for each; they also show as events on charts and the Events page (kind: pollution).</p></div>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><PollutionView /></Suspense>;
}
