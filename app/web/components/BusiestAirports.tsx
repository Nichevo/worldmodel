"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { get } from "@/lib/api";
import { compact } from "@/lib/format";

// Transport > Air: the busiest airports with their passengers a year, filtered by country or
// region, year and size, and ranked by passengers, freight, flights, growth, recovery since
// 2019 or international share.
export type AirportTableRow = { airport: string; iata: string | null; name: string; city: string | null; entity_id: string | null;
  country: string | null; year: number; passengers: number; change: number | null; vs_2019: number | null; intl_share: number | null;
  freight_t: number | null; flights_day: number | null; per_flight: number | null; now_day: number | null };
export type AirportTable = { rows: AirportTableRow[]; years: number[]; places: { id: string; name: string; type: string; n: number }[];
  total: number; has: Partial<Record<"freight_t" | "flights_day" | "intl_share" | "change" | "vs_2019" | "now_day", boolean>> };
type Sort = "passengers" | "freight" | "flights" | "growth" | "recovery" | "international";

const SORTS: [Sort, string][] = [["passengers", "Passengers"], ["growth", "Growth on the year before"], ["recovery", "Against 2019"],
  ["international", "International share"], ["freight", "Freight"], ["flights", "Flights"]];
const SIZES: [string, string][] = [["any", "Any size"], ["1m", "1 million+"], ["5m", "5 million+"], ["10m", "10 million+"],
  ["25m", "25 million+"], ["50m", "50 million+"]];
const GROUP_LABEL: Record<string, string> = { continent: "Continents", subregion: "Regions", intermediate_region: "Regions",
  bloc: "Blocs and groups", alliance: "Blocs and groups", group: "Blocs and groups" };

const pct = (p: number | null) => (p == null ? "" : `${p > 0 ? "+" : ""}${(p * 100).toFixed(Math.abs(p) < 0.1 ? 1 : 0)}%`);
const tone = (p: number | null) => (p == null ? undefined : p >= 0.03 ? "var(--good, #2a7)" : p <= -0.03 ? "var(--bad, #c33)" : undefined);
const day = (v: number | null) => (v == null ? "" : v >= 10 ? Math.round(v).toLocaleString() : v.toFixed(1));

export default function BusiestAirports() {
  const [place, setPlace] = useState("");
  const [year, setYear] = useState("");
  const [sort, setSort] = useState<Sort>("passengers");
  const [size, setSize] = useState("any");
  const [limit, setLimit] = useState(25);
  const [d, setD] = useState<AirportTable | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setErr(null);
    get<AirportTable>("/transport/airports", { place: place || undefined, year: year || undefined, sort, size, limit })
      .then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [place, year, sort, size, limit]);

  const groups = new Map<string, AirportTable["places"]>();
  for (const p of d?.places ?? []) {
    const k = p.type === "country" ? "Countries" : GROUP_LABEL[p.type] ?? "Other";
    groups.set(k, [...(groups.get(k) ?? []), p]);
  }
  const newest = d?.years[0];
  const has = d?.has ?? {};
  const showYear = !year && d?.rows.some((r) => r.year !== newest);
  return (
    <div className="card">
      <h3>Busiest airports</h3>
      <div className="chips-row small" style={{ gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
        <select value={place} onChange={(e) => setPlace(e.target.value)} aria-label="Where">
          <option value="">All countries</option>
          {["Continents", "Regions", "Blocs and groups", "Countries"].filter((k) => groups.has(k)).map((k) => (
            <optgroup key={k} label={k}>{groups.get(k)!.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.n})</option>)}</optgroup>))}
        </select>
        <select value={year} onChange={(e) => setYear(e.target.value)} aria-label="Year">
          <option value="">Latest year for each</option>{(d?.years ?? []).map((y) => <option key={y} value={y}>{y}</option>)}</select>
        <label>Rank by <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
          {SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <select value={size} onChange={(e) => setSize(e.target.value)} aria-label="Smallest size (passengers a year)">
          {SIZES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select value={limit} onChange={(e) => setLimit(+e.target.value)} aria-label="Rows">
          {[25, 50, 100, 250].map((n) => <option key={n} value={n}>Top {n}</option>)}</select>
      </div>
      {err ? <p className="error">{err}</p> : !d ? <p className="small muted">Loading…</p> : !d.rows.length ? (
        <p className="small muted">{d.years.length ? "No airports match these filters." : <>No airport figures loaded yet. Eurostat&apos;s come with
          a refresh (Settings &gt; Transport); other countries need files saved by hand (see <Link href="/data">Data status</Link>).</>}</p>
      ) : (
        <div style={{ maxHeight: 560, overflowY: "auto" }}>
          <table className="small">
            <thead><tr><th className="num">#</th><th>Airport</th><th>Country</th><th className="num">Passengers</th>
              {has.change ? <th className="num" title="Passengers against the year before">Year before</th> : null}
              {has.vs_2019 ? <th className="num" title="Passengers against 2019, before COVID">vs 2019</th> : null}
              {has.intl_share ? <th className="num" title="Share of passengers on international flights">Intl</th> : null}
              {has.freight_t ? <th className="num">Freight (t)</th> : null}
              {has.flights_day ? <th className="num" title="Commercial passenger flights a day (take-offs and landings), the year's average">Flights a day</th> : null}
              {has.flights_day ? <th className="num" title="Passengers per flight">Per flight</th> : null}
              {has.now_day ? <th className="num" title="Take-offs and landings a day over the last 7 days, from OpenSky's daily lists">Now a day</th> : null}
              {showYear ? <th className="num">Year</th> : null}</tr></thead>
            <tbody>{d.rows.map((r, i) => (
              <tr key={r.airport}>
                <td className="num muted">{i + 1}</td>
                <td>{r.name} <span className="muted">{r.iata ?? r.airport}</span></td>
                <td>{r.entity_id ? <Link href={`/entity/${r.entity_id}`}>{r.country ?? r.entity_id}</Link> : ""}</td>
                <td className="num">{compact(r.passengers)}</td>
                {has.change ? <td className="num" style={{ color: tone(r.change) }}>{pct(r.change)}</td> : null}
                {has.vs_2019 ? <td className="num" style={{ color: tone(r.vs_2019) }}>{pct(r.vs_2019)}</td> : null}
                {has.intl_share ? <td className="num">{r.intl_share == null ? "" : `${Math.round(r.intl_share * 100)}%`}</td> : null}
                {has.freight_t ? <td className="num">{r.freight_t ? compact(r.freight_t) : ""}</td> : null}
                {has.flights_day ? <td className="num">{day(r.flights_day)}</td> : null}
                {has.flights_day ? <td className="num">{r.per_flight ? Math.round(r.per_flight) : ""}</td> : null}
                {has.now_day ? <td className="num">{day(r.now_day)}</td> : null}
                {showYear ? <td className="num muted" style={r.year < (newest ?? 0) - 1 ? { color: "var(--warn, #b70)" } : undefined}
                  title={r.year < (newest ?? 0) - 1 ? "Older figures: this airport has not reported since" : undefined}>{r.year}</td> : null}
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {d && d.rows.length ? <p className="caption">{d.total > d.rows.length ? `Top ${d.rows.length} of ${d.total} airports. ` : `${d.total} airports. `}
        Passengers a year (arriving and leaving). Eurostat for Europe (UK airports up to 2019); other countries from files saved by hand
        (Australia BITRE, UK CAA, US BTS, New Zealand airports).{showYear ? " Years in orange are two or more behind the newest." : ""}</p> : null}
    </div>
  );
}
