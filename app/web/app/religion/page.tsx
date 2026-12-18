"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import EChart from "@/components/EChart";
import Flag from "@/components/Flag";
import WorldMap from "@/components/WorldMapLazy";
import type { Scale } from "@/components/WorldMap";
import ReligionCountry from "@/components/ReligionTop";
import ReligionLinks, { type LinksState } from "@/components/religion/ReligionLinks";
import ReligionScan from "@/components/religion/ReligionScan";
import { api, type Religion } from "@/lib/api";
import { useEntityNames } from "@/lib/flags";
import { cardLinesOption } from "@/lib/charts";
import { people, relColor, religionLines, SOURCE_NOTE } from "@/lib/people";

// Religion around the world: each religion's share of the world over time (one source at a
// time), and a map of the largest religion, any one religion's share, or its change. The Links tab
// compares a religion measure with fighting, democracy and more, before and after income,
// temperature and region are taken into account (components/religion/ReligionLinks.tsx).
type Mode = "largest" | "share" | "change";
type Tab = "map" | "scan" | "links";
const DEFAULT_ACCOUNT = ["income", "temp", "region"];

function ReligionPage() {
  const router = useRouter();
  const params = useSearchParams();
  const nameOf = useEntityNames();
  const [d, setD] = useState<Religion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>((params.get("mode") as Mode) || "largest");
  const [group, setGroup] = useState(params.get("group") || "none");
  const [year, setYear] = useState<number | undefined>(params.get("year") ? +params.get("year")! : undefined);
  const [since, setSince] = useState<number | undefined>(params.get("since") ? +params.get("since")! : undefined);
  const [tab, setTab] = useState<Tab>(params.get("tab") === "links" ? "links" : params.get("tab") === "scan" ? "scan" : "map");
  const [links, setLinks] = useState<LinksState>({
    measure: params.get("measure") || "rel:muslim", outcome: params.get("outcome") || "fighting_deaths_100k",
    account: params.has("account") ? (params.get("account") ?? "").split(",").filter(Boolean) : DEFAULT_ACCOUNT,
    lo: params.get("lo") ? +params.get("lo")! : 1990, hi: params.get("hi") ? +params.get("hi")! : 2023 });
  useEffect(() => { // smaller groups have no change map (counted until 2010 only): use the group they are part of
    if (mode === "change" && group.includes(".")) setGroup(group.split(".")[0]);
  }, [mode, group]);
  useEffect(() => {
    if (tab !== "map") return;
    let live = true;
    api.religion(year, group, mode === "change" ? since ?? 1990 : undefined)
      .then((x) => { if (live) { setD(x); setError(null); } }).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [year, group, since, mode, tab]);
  useEffect(() => {
    const q = tab === "links"
      ? new URLSearchParams({ tab, measure: links.measure, outcome: links.outcome, account: links.account.join(","), lo: String(links.lo), hi: String(links.hi) })
      : tab === "scan" ? new URLSearchParams({ tab, measure: links.measure, account: links.account.join(",") })
      : new URLSearchParams({ mode, group, ...(year ? { year: String(year) } : {}), ...(since ? { since: String(since) } : {}) });
    router.replace(`/religion?${q}`, { scroll: false });
  }, [mode, group, year, since, tab, links]); // eslint-disable-line react-hooks/exhaustive-deps
  const source = d?.sources.find((s) => s.id === src) ?? d?.sources[0];
  const lines = useMemo(() => (d && source ? religionLines(d.world[source.id] ?? [], d.groups) : []), [d, source]);
  const option = useCallback(() => cardLinesOption(lines, { unit: "%", decimals: 1, stack: true, max: 100 }), [lines]);
  const tabs = (
    <>
      <div className="title-row">
        <h1>Religion</h1>
        <span className="muted small">{tab === "map" ? "Each religion's share of the world over time, and by country"
          : tab === "scan" ? "One religion measure against every figure, before and after income, temperature and region"
          : "Religion against fighting, democracy and more, before and after other things are taken into account"}</span>
      </div>
      <div className="seg" role="tablist" aria-label="Religion views" style={{ width: "max-content", maxWidth: "100%" }}>
        {([["map", "Map and shares"], ["scan", "Lines up with"], ["links", "Links"]] as [Tab, string][]).map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{label}</button>))}
      </div>
    </>
  );
  if (tab === "scan") {
    return <div className="grid">{tabs}<ReligionScan state={links} set={(p) => setLinks((s) => ({ ...s, ...p }))}
      openLinks={(outcome, lo, hi) => { setLinks((s) => ({ ...s, outcome, lo, hi })); setTab("links"); window.scrollTo(0, 0); }} /></div>;
  }
  if (tab === "links") {
    return <div className="grid">{tabs}<ReligionLinks state={links} set={(p) => setLinks((s) => ({ ...s, ...p }))} /></div>;
  }
  if (error) return <div className="grid">{tabs}<p className="error">{error}</p></div>;
  if (!d) return <div className="grid">{tabs}<p className="muted">Loading…</p></div>;
  const names: Record<string, string> = Object.fromEntries([...d.groups, ...(d.small ?? [])].map((g) => [g.id, g.name]));
  const isSmall = group.includes(".");
  if (!d.sources.length) {
    return (
      <div className="grid">
        {tabs}
        <p>No religion figures loaded yet. Run <code>.\refresh.bat</code> for the Correlates of War data, and save Pew&apos;s table of
          religious composition by country into <code>var\manual\pew_religion</code> (Data status has the link). Each country page
          still shows what the CIA Factbook says in each edition.</p>
      </div>
    );
  }
  const order = d.groups.map((g) => g.id);
  const rows = d.map.rows;
  const values = rows.map((r) => ({ entity_id: r.entity_id, status: "E",
    value: mode === "largest" ? (r.largest ? order.indexOf(r.largest) : null) : mode === "share" ? r.share : r.change ?? null }))
    .filter((v) => v.value !== null) as { entity_id: string; value: number; status: string }[];
  const scale: Scale | undefined = mode === "largest" ? { breaks: order.slice(1).map((_, i) => i + 0.5), colors: order.map(relColor) } : undefined;
  const latest = d.world[source?.id ?? ""]?.filter((p) => !p.projected).at(-1);
  const sorted = [...rows].sort((a, b) => mode === "change" ? (b.change ?? -1e9) - (a.change ?? -1e9) : (b.share ?? -1) - (a.share ?? -1));
  return (
    <div className="grid">
      {tabs}
      <ReligionCountry world={d.world} groups={d.groups} />
      <div className="card">
        <div className="card-head">
          <h3>The world{latest ? `, ${latest.year}: ${people(latest.people ?? 0)} people counted` : ""}</h3>
          <div className="seg small" role="group" aria-label="Source">
            {d.sources.map((s) => <button key={s.id} className={s === source ? "on" : ""} aria-pressed={s === source} onClick={() => setSrc(s.id)}>{s.name}</button>)}
          </div>
        </div>
        <EChart option={option} height={300} label="Religion: share of the world" />
        <p className="caption">{SOURCE_NOTE[source?.id ?? ""]} Countries weighted by their people. Sources count differently, so each has its own chart.</p>
      </div>
      <div className="card">
        <div className="chips-row small">
          <div className="seg" role="group" aria-label="Colour the map by">
            {([["largest", "Largest religion"], ["share", "Share of one religion"], ["change", "Change since"]] as [Mode, string][]).map(([m, label]) => (
              <button key={m} className={mode === m ? "on" : ""} aria-pressed={mode === m} onClick={() => setMode(m)}>{label}</button>
            ))}
          </div>
          {mode !== "largest" && (
            <label>Religion <select value={group} onChange={(e) => setGroup(e.target.value)}>
              <optgroup label="Main groups">{d.groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}</optgroup>
              {mode === "share" && !!d.small?.length && (
                <>
                  <optgroup label="Smaller groups">{d.small.filter((g) => !g.id.startsWith("jewish.")).map((g) => <option key={g.id} value={g.id}>{g.name} (in {g.inside})</option>)}</optgroup>
                  <optgroup label="Branches">{d.small.filter((g) => g.id.startsWith("jewish.")).map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}</optgroup>
                </>
              )}</select></label>
          )}
          {mode === "change" && (
            <label>since <select value={since ?? 1990} onChange={(e) => setSince(+e.target.value)}>
              {d.years.filter((y) => y < (d.map.year ?? 9999)).map((y) => <option key={y} value={y}>{y}</option>)}</select></label>
          )}
          <label>Year <select value={d.map.year ?? ""} onChange={(e) => setYear(+e.target.value)}>
            {d.years.map((y) => <option key={y} value={y}>{y}</option>)}</select></label>
        </div>
        {mode === "largest" && (
          <div className="chips-row small">
            {d.groups.map((g) => <span key={g.id}><i className="dot" style={{ background: relColor(g.id) }} /> {g.name} ({rows.filter((r) => r.largest === g.id).length})</span>)}
          </div>
        )}
        <div className="map-box">
          <WorldMap fill values={values} unit={mode === "largest" ? "" : "%"} decimals={1} diverging={mode === "change"} scale={scale} hideScale={mode === "largest"}
            onPick={(iso3) => router.push(`/entity/${iso3}#religion`)} />
        </div>
        <p className="caption">{mode === "largest" ? "Each country's largest religious group" : mode === "share" ? `${names[group]}: share of each country's people`
          : `${names[group]}: change in share since ${since ?? 1990}, in percentage points`}, {d.map.year}. {isSmall && mode === "share"
            ? "Pew does not count smaller groups, so each country shows its latest count at or before this year: Correlates of War (to 2010) or a CIA Factbook line that names the group (the table gives the year)."
            : "Best source each country has that year (Pew, then Correlates of War)."}</p>
      </div>
      <div className="card">
        <h3>{mode === "largest" ? `${names[group]} by country` : mode === "share" ? `${names[group]} by country` : `Biggest changes: ${names[group]}`}, {d.map.year}</h3>
        <table className="small">
          <thead><tr><th>Country</th><th>{names[group]}</th>{isSmall && mode === "share" && <th>Counted</th>}{mode === "change" && <th>Change</th>}<th>Largest</th></tr></thead>
          <tbody>
            {sorted.slice(0, 30).map((r) => (
              <tr key={r.entity_id}>
                <td><Link href={`/entity/${r.entity_id}#religion`}><Flag id={r.entity_id} />{nameOf(r.entity_id)}</Link></td>
                <td>{r.share === null ? "–" : `${r.share.toFixed(r.share < 1 ? 2 : 1)}%`}</td>
                {isSmall && mode === "share" && <td className="muted">{r.share_year ?? "–"}{r.share_source === "cia_factbook" ? " (Factbook)" : r.share_source === "cow_religion" ? " (CoW)" : ""}</td>}
                {mode === "change" && <td>{r.change !== undefined ? `${r.change > 0 ? "+" : ""}${r.change.toFixed(1)}` : "–"}</td>}
                <td>{r.largest ? <><i className="dot" style={{ background: relColor(r.largest) }} /> {names[r.largest]} {(r.largest_share ?? 0).toFixed(0)}%</> : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="caption">Moving together is not cause and effect: the <button className="link" onClick={() => setTab("links")}>Links tab</button> compares religion
          with fighting, democracy and more after income, temperature and region are taken into account.</p>
      </div>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><ReligionPage /></Suspense>;
}
