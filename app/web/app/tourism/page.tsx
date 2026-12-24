"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import Aged from "@/components/Aged";
import AskButton from "@/components/AskButton";
import Grid from "@/components/Grid";
import IndicatorSet from "@/components/IndicatorSet";
import Tabs from "@/components/Tabs";
import OneCountry from "@/components/OneCountry";
import WorldMap from "@/components/WorldMapLazy";
import { RecoveryCard, useKeys } from "@/components/PageLook";
import { api, type TourismPage } from "@/lib/api";
import { compact } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { useView } from "@/lib/tab";
import { TOURISM_VIEWS, viewLabel } from "@/lib/views";

// Tourism: visitors and where they go, what they spend, how countries rank, World Heritage
// sites, and New Zealand in full. One country's figures are on its own page.

type Tab = "visitors" | "money" | "standing" | "nz";
const INTRO: Record<Tab, string> = {
  visitors: "Overnight visitors from abroad and trips abroad by each country's people. COVID-19 border closures in 2020 cut arrivals by about three quarters; most countries were back near 2019 by 2024.",
  money: "What visitors spend, and tourism's share of what a country earns from abroad. Small islands (Fiji, the Maldives, the Caribbean) depend on it most.",
  standing: "The World Economic Forum's Travel and Tourism Development Index, World Heritage sites (the map; red rings are in danger) and the places with a million or more visitors a year.",
  nz: "New Zealand in full: arrivals by country and purpose (Stats NZ), visitor spending (MBIE International Visitor Survey), and tourism's share of GDP and jobs (Tourism Satellite Account), from files saved by hand.",
};

function TourismView() {
  const [tab] = useView<Tab>(TOURISM_VIEWS);
  const [p, setP] = useState<TourismPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const keys = useKeys();
  useEffect(() => {
    api.tourism().then(setP).catch((e) => setError(String(e.message || e)));
    logHistory({ kind: "page", title: "Tourism", url: "/tourism", detail: "page" });
  }, []);
  if (error) return <p className="error">{error}</p>;
  if (!p) return <p className="muted">Loading…</p>;
  const notLoaded = <p>Nothing stored for this yet. The World Bank&apos;s figures come with <code>.\refresh.bat</code>; UN Tourism, the WEF index and New Zealand&apos;s
    files are saved by hand (see <Link href="/data">Data status</Link>).</p>;
  return (
    <Grid className="sector-page">
      <div className="title-row"><h1>Tourism</h1>
        <AskButton title={`Tourism: ${viewLabel(TOURISM_VIEWS, tab)}`} parts={async () => [
          { key: "description", kind: "description", label: "What this tab shows", text: INTRO[tab] },
          { key: "data", kind: "data", label: "Most visited countries", text: p.top.map((t) => `${t.name}: ${t.value} (${t.year})`).join("\n") },
        ]} />
        <OneCountry about="tourism" section="places" card="tourism" /></div>
      <Tabs page={TOURISM_VIEWS} tab={tab} />
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{INTRO[tab]}</p>
      {tab === "visitors" && (p.tabs.visitors.includes("tourist_arrivals") || p.tabs.visitors.includes("unt_arrivals")) ? (
        <RecoveryCard indicator={p.tabs.visitors.includes("unt_arrivals") ? "unt_arrivals" : "tourist_arrivals"} keys={keys} label="Visitors from abroad a year" />
      ) : null}
      {tab === "money" && (p.tabs.money.includes("tourism_receipts_usd") || p.tabs.money.includes("unt_receipts_usd")) ? (
        <RecoveryCard indicator={p.tabs.money.includes("unt_receipts_usd") ? "unt_receipts_usd" : "tourism_receipts_usd"} keys={keys} label="What visitors spend, US$" />
      ) : null}
      {tab === "visitors" && p.top.length ? (
        <div className="card"><h3>Most visitors in <Aged period={p.top[0].year} /></h3><table className="small"><tbody>{p.top.map((t, i) => (
          <tr key={t.entity_id}><td className="num muted">{i + 1}</td><td><Link href={`/entity/${t.entity_id}`}>{t.name}</Link></td>
            <td className="num">{compact(t.value)}</td></tr>))}</tbody></table>
          <p className="caption">{p.names[p.top[0].indicator]?.name ?? p.top[0].indicator}, every country in the same year: the newest that nearly all of them report.
            {p.top[0].indicator === "tourist_arrivals" ? " The World Bank's figures stop in 2020, when borders closed. Newer ones show here once UN Tourism's file is saved (Data status)." : ""}</p></div>
      ) : null}
      {tab === "standing" ? (
        <div className="card">
          <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} hideScale layers={["heritage_sites", "visited_sites"]} onPick={() => {}} /></div>
          <p className="caption">{(p.loaded.heritage_sites ?? 0).toLocaleString()} World Heritage sites (UNESCO) and {(p.loaded.visited_sites ?? 0).toLocaleString()} places
            with a million or more visitors a year (Wikidata). Hover for names.</p>
        </div>
      ) : null}
      <IndicatorSet ids={p.tabs[tab]} empty={notLoaded} />
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><TourismView /></Suspense>;
}
