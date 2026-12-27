"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { get } from "@/lib/api";

// When the space stations pass over a city in the next three days: rise and set in local time,
// where to look, how high they get, and whether they can be seen (sunlit in a dark sky).
type Pass = { name: string; id: string | number; rise: string; set: string; minutes: number; max_el: number; from: string; to: string; visible: boolean };
type Passes = { passes: Pass[]; error?: string | null };

const PLACES: [string, number, number][] = [
  ["Auckland", -36.85, 174.76], ["Wellington", -41.29, 174.78], ["Christchurch", -43.53, 172.64], ["Dunedin", -45.87, 170.5],
  ["Sydney", -33.87, 151.21], ["Melbourne", -37.81, 144.96], ["Brisbane", -27.47, 153.03], ["Perth", -31.95, 115.86],
  ["London", 51.51, -0.13], ["New York", 40.71, -74.01], ["Washington", 38.9, -77.04], ["Los Angeles", 34.05, -118.24],
  ["Tokyo", 35.68, 139.69], ["Singapore", 1.35, 103.82],
];

const when = (iso: string) => new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`)
  .toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export default function PassesView() {
  const [place, setPlace] = useState(0);
  const [onlyVisible, setOnlyVisible] = useState(false);
  const [data, setData] = useState<Passes | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const [, lat, lon] = PLACES[place];
    setData(null); setFailed(false);
    get<Passes>(`/space/passes?lat=${lat}&lon=${lon}&days=3`).then(setData).catch(() => setFailed(true));
  }, [place]);
  const rows = (data?.passes ?? []).filter((p) => !onlyVisible || p.visible);
  return (
    <section className="card">
      <h2>Space stations passing over</h2>
      <p className="small muted">The International Space Station and China&apos;s Tiangong over the next three days, at least 10° above the horizon. &quot;Can be seen&quot; means the station is in sunlight while your sky is dark: it looks like a bright star moving steadily, with no blinking. Times are in your computer&apos;s time zone.</p>
      <div className="row" style={{ gap: 12, flexWrap: "wrap", alignItems: "center" }}>
        <label className="small">Over{" "}
          <select value={place} onChange={(e) => setPlace(Number(e.target.value))} aria-label="City">
            {PLACES.map(([n], i) => <option key={n} value={i}>{n}</option>)}
          </select></label>
        <label className="small"><input type="checkbox" checked={onlyVisible} onChange={(e) => setOnlyVisible(e.target.checked)} /> Only passes you can see</label>
      </div>
      {failed ? <p className="small">The passes could not be worked out: the API did not answer.</p>
        : !data ? <p className="small muted">Working out the passes…</p>
        : data.error && !data.passes.length ? <p className="small">{data.error}</p>
        : !rows.length ? <p className="small muted">No {onlyVisible ? "visible " : ""}passes in the next three days.</p>
        : (
          <table className="table small passes">
            <thead><tr><th>Station</th><th>Rises</th><th>Look</th><th>Highest</th><th>Lasts</th><th>Can be seen</th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={`${p.id}-${p.rise}`} className={p.visible ? "pass-visible" : ""}>
                  <td>{/ISS|ZARYA/i.test(p.name) ? "ISS" : /TIANHE|CSS/i.test(p.name) ? "Tiangong" : p.name}</td>
                  <td>{when(p.rise)}</td>
                  <td>{p.from} to {p.to}</td>
                  <td>{p.max_el}°</td>
                  <td>{Math.round(p.minutes)} min</td>
                  <td>{p.visible ? "Yes" : "No"}</td>
                </tr>))}
            </tbody>
          </table>)}
      <p className="small">Which imaging, weather and radar satellites passed over {PLACES[place][0]} this week, and the pictures they took:{" "}
        <Link href={`/spotting?tab=watched&lon=${PLACES[place][2]}&lat=${PLACES[place][1]}`}>Who watched here</Link> on the Satellite page.</p>
    </section>
  );
}
