"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import Grid from "@/components/Grid";
import ShockExplorer from "@/components/ShockExplorer";
import { logHistory } from "@/lib/history";

// Big shocks: every area with shocks typed in (oil, gas, food, fertiliser, metals, gold, share
// markets, inflation, interest rates, unemployment, house prices, output, exchange rates, supply
// chains), each on its long timeline with a band per shock, and Compare the shocks. The same
// cards sit on Sectors > Commodity prices, Economy > Shocks, Currencies and Transport > Port pressure.
function ShocksPage() {
  const params = useSearchParams();
  const router = useRouter();
  const area = params.get("area") ?? undefined;
  useEffect(() => { logHistory({ kind: "page", title: "Big shocks", url: `/shocks${area ? `?area=${area}` : ""}`, detail: "page" }); }, [area]);
  return (
    <Grid className="sector-page">
      <div className="title-row"><h1>Big shocks</h1></div>
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>Oil embargoes, crashes, wars and pandemics on the long timeline, each with a short note, and
        lined up side by side to see which ones were alike. Pick an area; the grey bands on the timeline are exactly the months the
        comparison draws. Charts elsewhere with event bands have <b>Compare these</b> in their ⋯ menu, and the longer stories are
        on <Link href="/episodes">Episodes</Link>.</p>
      <ShockExplorer area={area} entity={params.get("country") ?? undefined}
        onArea={(id) => router.replace(`/shocks?area=${id}`, { scroll: false })} />
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><ShocksPage /></Suspense>;
}
