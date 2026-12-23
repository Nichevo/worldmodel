"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { CardGuard, Cards } from "@/components/Grid";
import AreaMap from "@/components/query/AreaMap";
import InsideCard from "@/components/maps/InsideCard";
import { WatchPlaceDialog } from "@/components/whatsnew/Dialogs";
import { toast } from "@/lib/ai";
import { notesApi } from "@/lib/whatsnew";
import { EMPTY as EMPTY_QUERY, queryHref, type Area } from "@/lib/query";

// Draw an area (Explore > Draw an area, or the main map's right-click): a circle, a box or a free shape, and
// what the app holds inside it. The area is kept in the address, so it can be bookmarked or kept in favourites.
export default function AreaPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><AreaView /></Suspense>;
}

function parse(s: string | null): Area | null {
  if (!s) return null;
  try { return JSON.parse(s) as Area; } catch { return null; }
}

function AreaView() {
  const params = useSearchParams();
  const router = useRouter();
  const area = parse(params.get("a"));
  const [watch, setWatch] = useState(false);
  const set = (a: Area | null) => router.replace(a ? `/area?a=${encodeURIComponent(JSON.stringify(a))}` : "/area");
  const mid = (a: Area): [number, number] => a.kind === "circle" ? [a.lon, a.lat]
    : a.kind === "box" ? [(a.w + (a.e < a.w ? a.e + 360 : a.e)) / 2, (a.s + a.n) / 2]
    : [a.points.reduce((t, p) => t + p[0], 0) / a.points.length, a.points.reduce((t, p) => t + p[1], 0) / a.points.length];
  const keep = async () => {
    if (!area) return;
    const [lon, lat] = mid(area);
    const text = window.prompt("A note for this area (kept in Mine > Notes, with a link back here)", "");
    if (text == null) return;
    await notesApi.add({ kind: "place", lat, lon, title: "Drawn area", text: `${text}\n${window.location.href}` });
    toast("Kept in Mine > Notes");
  };
  const km = area?.kind === "circle" ? area.km : 300;
  return (
    <Cards>
      <div className="title-row"><h1>Draw an area</h1><span className="muted small">and see what is inside it</span></div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 2fr) minmax(280px, 1fr)", gap: 12 }}>
        <CardGuard><AreaMap area={area} onArea={set} rows={[]} height={560} /></CardGuard>
        <div>
          {!area && <div className="card"><p>Pick <b>Circle</b>, <b>Box</b> or <b>Free shape</b> above the map and draw. The people, places, crops and animals inside show here.</p></div>}
          <InsideCard area={area} actions={area && <>
            {" · "}<Link href={queryHref({ ...EMPTY_QUERY, area })}>Query this area</Link>
            {" · "}<button className="link small" onClick={() => setWatch(true)}>Watch this area</button>
            {" · "}<button className="link small" onClick={keep}>Keep it in my notes</button></>} />
        </div>
      </div>
      {watch && area && <WatchPlaceDialog lat={mid(area)[1]} lon={mid(area)[0]} onClose={() => setWatch(false)} />}
      <p className="caption">A watch is a circle round the middle of the area ({Math.round(km)} km for a circle; set it in the watch box). The Query page can list rows inside the same area.</p>
    </Cards>
  );
}
