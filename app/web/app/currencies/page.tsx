"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import ShockExplorer from "@/components/ShockExplorer";
import { Spark } from "@/components/EconomyNowCard";
import { openHistory } from "@/components/HistoryPopup";
import { api, type CurrencyRow, type Currencies } from "@/lib/api";
import { logHistory } from "@/lib/history";
import { dayText } from "@/lib/format";

// The Currencies page: every currency priced in the one picked (New Zealand dollar by default),
// with day, month and year changes, the BIS real trade-weighted index, cheap or dear against its
// ten-year average, the policy-rate gap and the commodity the currency has followed most closely.
// The base, filter and sort are kept in the address (?base=USD&kind=tied&sort=year_down).

type Kind = "all" | "majors" | "tied";
type Key = "name" | "day" | "month" | "year" | "twi" | "cheap_dear" | "rate_gap" | "tie";

const sign = (v: number | null, digits = 1, suffix = "%") =>
  v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(digits)}${suffix}`;
const tone = (v: number | null): React.CSSProperties =>
  v == null ? { color: "var(--ink-3)" } : { color: v > 0 ? "var(--pos, #174a9c)" : v < 0 ? "var(--neg, #a8460a)" : undefined };

function rateText(v: number): string {
  const d = v >= 100 ? 1 : v >= 10 ? 2 : v >= 1 ? 3 : 4;
  return v.toFixed(d);
}

function sortValue(r: CurrencyRow, k: Key): number | string {
  switch (k) {
    case "name": return r.name;
    case "twi": return r.twi?.value ?? -1e9;
    case "tie": return r.tie?.r ?? -1e9;
    default: return (r[k] as number | null) ?? -1e9;
  }
}

function CurrenciesPage() {
  const router = useRouter();
  const params = useSearchParams();
  const base = params.get("base") ?? "NZD";
  const kind = (params.get("kind") ?? "all") as Kind;
  const sort = params.get("sort") ?? "name_up";
  const [d, setD] = useState<Currencies | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { logHistory({ kind: "page", title: "Currencies", url: "/currencies", detail: "page" }); }, []);
  useEffect(() => {
    let live = true;
    setErr(null);
    api.economyCurrencies(base).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [base]);
  const go = (next: { base?: string; kind?: string; sort?: string }) => {
    const p = new URLSearchParams({ base: next.base ?? base, kind: next.kind ?? kind, sort: next.sort ?? sort });
    router.replace(`/currencies?${p}`, { scroll: false });
  };
  const [key, dir] = sort.split("_") as [Key, "up" | "down"];
  const rows = useMemo(() => {
    const xs = (d?.rows ?? []).filter((r) => kind === "all" || (kind === "majors" ? r.major : !!r.tie));
    return [...xs].sort((a, b) => {
      const va = sortValue(a, key), vb = sortValue(b, key);
      const c = typeof va === "string" ? va.localeCompare(vb as string) : (va as number) - (vb as number);
      return dir === "down" ? -c : c;
    });
  }, [d, kind, key, dir]);
  const th = (k: Key, label: string, title?: string) => (
    <th className={k === "name" ? "" : "c"} title={title} style={{ cursor: "pointer" }} aria-sort={key === k ? (dir === "up" ? "ascending" : "descending") : "none"}
      onClick={() => go({ sort: `${k}_${key === k && dir === "down" ? "up" : key === k ? "down" : k === "name" ? "up" : "down"}` })}>
      {label}{key === k ? (dir === "up" ? " ▲" : " ▼") : ""}</th>
  );
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  return (
    <Grid>
      <div className="title-row"><h1>Currencies</h1> <Help note="currencies" /></div>
      <div className="card">
        <div className="long-tools">
          <div className="chips-row small"><span className="muted">Priced in:</span>
            {d.bases.map((b) => (
              <button key={b.code} className={`chip${d.base === b.code ? " on" : ""}`} aria-pressed={d.base === b.code} title={b.name}
                onClick={() => go({ base: b.code })}>{b.code}</button>))}</div>
          <div className="seg small" role="group" aria-label="Which currencies">
            {([["all", "All"], ["majors", "Majors"], ["tied", "Tied to a commodity"]] as [Kind, string][]).map(([k, label]) => (
              <button key={k} aria-pressed={kind === k} className={kind === k ? "on" : ""} onClick={() => go({ kind: k })}>{label}</button>))}
          </div>
        </div>
        {!rows.length ? <p className="muted">No exchange rates stored yet. They come from the ECB and the Fed&apos;s H.10 during <code>.\refresh.bat</code>.</p> : (
          <div style={{ overflowX: "auto" }}>
            <table className="small sx-table">
              <thead><tr>
                {th("name", "Currency")}<th className="c">{d.base} per unit</th>
                {th("day", "Day")}{th("month", "Month")}{th("year", "Year")}<th>Last year</th>
                {th("twi", "Trade-weighted", "BIS real effective exchange rate index (2020 = 100), latest month, and its change on the year")}
                {th("cheap_dear", "Cheap or dear", "The real trade-weighted index against its own ten-year average: above is dear, below is cheap")}
                {th("rate_gap", "Rate gap", `Its central bank policy rate less ${d.base}'s${d.base_rate != null ? ` (${d.base_rate.toFixed(2)}%)` : ""}, in points`)}
                {th("tie", "Tied to", "The price of something the country sells that its currency has moved with most closely, month by month over five years, with the dollar's own moves taken out")}
              </tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.currency}>
                  <td><Link href={`/entity/${r.entity_id}#currency`}><b>{r.currency}</b> {r.name}</Link></td>
                  <td className="c" title={`On ${dayText(r.date)}`}><b>{rateText(r.value)}</b></td>
                  <td className="c" style={tone(r.day)}>{sign(r.day, 2)}</td>
                  <td className="c" style={tone(r.month)}>{sign(r.month)}</td>
                  <td className="c" style={tone(r.year)}>{sign(r.year)}</td>
                  <td style={{ cursor: "pointer" }} title="Whole history against the US dollar"
                    onClick={() => openHistory({ indicator: "fx_usd_d", entity: r.entity_id, name: r.country || r.name, label: `${r.currency} exchange rate`,
                      note: "Daily rate against the US dollar (the base picked above is not applied here)." })}><Spark points={r.spark} width={100} height={20} /></td>
                  <td className="c">{r.twi ? <>{r.twi.value.toFixed(1)} <span className="muted" style={tone(r.twi.year)}>{sign(r.twi.year)}</span></> : "–"}</td>
                  <td className="c" style={{ color: r.cheap_dear == null ? "var(--ink-3)" : undefined }}>
                    {r.cheap_dear == null ? "–" : Math.abs(r.cheap_dear) < 3 ? "about usual" : `${r.cheap_dear > 0 ? "dear" : "cheap"} ${Math.abs(r.cheap_dear).toFixed(0)}%`}</td>
                  <td className="c">{sign(r.rate_gap, 2, " pt")}</td>
                  <td>{r.tie ? <Link href={`/sectors?tab=prices&ids=${r.tie.price_id}`} title={`Correlation of monthly changes ${r.tie.r.toFixed(2)} over ${r.tie.months} months`}>{r.tie.name.replace(/,.*$/, "")}</Link> : <span className="muted">–</span>}</td>
                </tr>))}</tbody>
            </table>
          </div>
        )}
        <p className="caption">How many {d.base_name}s one unit of each currency buys. Daily rates from the ECB and the Fed&apos;s H.10; a rise means the currency got dearer in {d.base}.
          Trade-weighted and real rates from the BIS (monthly). &quot;Tied to&quot; names the thing the country sells whose price the currency has followed most closely
          over five years, with the dollar&apos;s own moves taken out (a correlation of monthly changes of at least 0.25; most currencies follow none); click it to see the price.
          Click a currency for the Currency card on its country page.</p>
      </div>
      <ShockExplorer groups={["currencies"]} area="fx" />
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><CurrenciesPage /></Suspense>;
}
