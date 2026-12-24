"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type * as maplibregl from "maplibre-gl";
import type { EChartsOption } from "echarts";
import AskButton from "@/components/AskButton";
import EChart from "@/components/EChart";
import Grid from "@/components/Grid";
import Tile from "@/components/Tile";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark, MapOutline } from "@/components/WorldMap";
import { chrome } from "@/lib/charts";
import { compact } from "@/lib/format";
import { big, geo, HEADING_COLOR, SIDE_COLORS, type Heading, type WarProfile, type WarSummary } from "@/lib/geopol";
import { cssVar } from "@/lib/colors";
import { api, type NewsdeskUpdate } from "@/lib/api";
import WarUpdates, { countUpdates, UpdateCounts } from "@/components/wars/WarUpdates";

// Wars > Current wars: every war in the contract's conflicts.yaml, with days running, deaths recorded since it began
// (UCDP and ACLED apart), which way it is heading (our own figures: four weeks against the four before) and, for one
// war, its sides and backers, deaths by month, where the fighting is and how many people have fled.

const esc = (v: unknown) => String(v ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

export function HeadingChip({ h }: { h: Heading }) {
  if (!h.word) return <span className="muted small">no recent events held</span>;
  const arrow = h.word === "escalating" ? "▲" : h.word === "calming" ? "▼" : "▬";
  return <span className="small" style={{ color: HEADING_COLOR[h.word], fontWeight: 600, whiteSpace: "nowrap" }}
    title={h.now && h.prior ? `Last 4 weeks to ${h.to}: ${h.now.deaths} deaths in ${h.now.events} events; 4 weeks before: ${h.prior.deaths} in ${h.prior.events} (${h.source === "acled" ? "ACLED" : "UCDP"})` : undefined}>
    {arrow} {h.word}</span>;
}

// Three steps (calming, about the same, escalating) with this month's lit and last month's marked.
function HeadingBar({ h }: { h: Heading }) {
  const steps: Heading["word"][] = ["calming", "about the same", "escalating"];
  return (
    <div>
      <div style={{ display: "flex", gap: 3 }} role="img" aria-label={`Heading: ${h.word ?? "unknown"}; four weeks before: ${h.before ?? "unknown"}`}>
        {steps.map((s) => (
          <div key={s ?? ""} style={{ flex: 1, textAlign: "center" }}>
            <div style={{ height: 14, borderRadius: 4, background: h.word === s ? HEADING_COLOR[s!] : cssVar("--grid") || "#e9ecef",
              outline: h.before === s ? `2px dashed ${cssVar("--ink-2") || "#495057"}` : undefined, outlineOffset: 1 }} />
            <div className="small" style={{ color: h.word === s ? HEADING_COLOR[s!] : undefined, fontWeight: h.word === s ? 600 : 400 }}>{s}</div>
          </div>
        ))}
      </div>
      <p className="caption" style={{ marginTop: 4 }}>
        {h.now && h.prior ? <>Last four weeks to {h.to}: {h.now.deaths.toLocaleString()} deaths in {h.now.events.toLocaleString()} events, against {h.prior.deaths.toLocaleString()} in {h.prior.events.toLocaleString()} the four weeks before ({h.source === "acled" ? "ACLED" : "UCDP"}). Dashed: the same reading four weeks earlier ({h.before}).</> : h.why}
        {h.crisiswatch?.length ? <> CrisisWatch: {h.crisiswatch.map((c) => `${c.entity_id} ${c.word} (${c.month})`).join(", ")}.</> : null}
      </p>
    </div>
  );
}

function monthsOption(w: WarProfile): EChartsOption {
  const base = chrome();
  return {
    ...base, grid: { left: 8, right: 12, top: 28, bottom: 8, containLabel: true },
    legend: { top: 0, textStyle: { color: cssVar("--ink-2") } },
    tooltip: { ...(base.tooltip as object), trigger: "axis" },
    xAxis: { type: "category", data: w.months.map((m) => m.month), axisLabel: { color: cssVar("--muted") } },
    yAxis: { type: "value", axisLabel: { color: cssVar("--muted"), formatter: (v: number) => compact(v) }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    series: [
      { name: "UCDP", type: "bar", data: w.months.map((m) => m.ucdp), itemStyle: { color: "#c92a2a" } },
      { name: "ACLED", type: "bar", data: w.months.map((m) => m.acled), itemStyle: { color: "#f08c00" } },
    ],
  };
}

function Profile({ id, onBack }: { id: string; onBack: () => void }) {
  const router = useRouter();
  const [w, setW] = useState<WarProfile | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  useEffect(() => {
    let live = true;
    setW(null);
    geo.war(id).then((d) => live && setW(d)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [id]);
  const bounds = useMemo((): [[number, number], [number, number]] | null => {
    if (!w) return null;
    if (w.area) return [[w.area.west, w.area.south], [w.area.east, w.area.north]];
    if (!w.dots.length) return null;
    const lons = w.dots.map((d) => d.lon), lats = w.dots.map((d) => d.lat);
    return [[Math.min(...lons) - 1, Math.min(...lats) - 1], [Math.max(...lons) + 1, Math.max(...lats) + 1]];
  }, [w]);
  const fit = useCallback((m: maplibregl.Map | null) => {
    mapRef.current = m;
    if (m && bounds) m.fitBounds(bounds, { duration: 0, padding: 24, maxZoom: 6 });
  }, [bounds]);
  useEffect(() => { if (mapRef.current && bounds) mapRef.current.fitBounds(bounds, { duration: 0, padding: 24, maxZoom: 6 }); }, [bounds]);
  const months = useCallback(() => (w ? monthsOption(w) : {}), [w]);
  if (err) return <p className="error">{err}</p>;
  if (!w) return <p className="muted">Loading…</p>;
  const u = w.deaths.ucdp, a = w.deaths.acled;
  const top = Math.max(1, ...w.dots.map((d) => d.deaths));
  const marks: MapMark[] = w.dots.map((d, i) => ({ key: `d${i}`, lng: d.lon, lat: d.lat, color: "#c92a2a", opacity: 0.55,
    r: 2 + 9 * Math.sqrt(d.deaths / top), label: `<b>${esc(d.place ?? "")}</b><br/>${d.deaths.toLocaleString()} deaths in ${d.events} events, last 12 months` }));
  const outlines: MapOutline[] = [];
  w.sides.forEach((s, i) => {
    if (s.entity) outlines.push({ entity: s.entity, color: SIDE_COLORS[i] ?? "#868e96", label: `${s.name}` });
    for (const b of s.backers) if (b.entity && /^[A-Z]{3}$/.test(b.entity) && !outlines.some((o) => o.entity === b.entity))
      outlines.push({ entity: b.entity, color: SIDE_COLORS[i] ?? "#868e96", label: `Backs ${s.name}: ${b.how.join(", ")}${b.alleged ? " (alleged)" : ""}` });
  });
  const displaced = w.displaced.reduce((n, d) => n + (d.idps?.value ?? 0) + (d.refugees_from?.value ?? 0), 0);
  return (
    <Grid>
      <div className="title-row">
        <button className="link" onClick={onBack}>← All current wars</button>
        <h1 style={{ margin: 0 }}>{w.name}</h1>
        <AskButton title={`Current war: ${w.name}`} parts={() => [{ key: "data", kind: "data", label: "What the app holds on this war",
          text: [`${w.name} (${w.kind_label}, since ${w.began}): ${w.note ?? ""}`,
            ...w.sides.map((s) => `Side: ${s.name}; backers: ${s.backers.map((b) => `${b.name} (${b.how.join(", ")}${b.alleged ? ", alleged" : ""})`).join("; ") || "none listed"}`),
            u ? `UCDP deaths since it began: ${u.deaths} (low ${u.low}, high ${u.high})` : "", a ? `ACLED deaths since it began: ${a.deaths}` : "",
            `Heading: ${w.heading.word ?? "unknown"} (four weeks before: ${w.heading.before ?? "unknown"})`].join("\n") }]} />
      </div>
      <p className="ink-2">{w.kind_label} · {w.region} · since {w.began}. {w.note}</p>
      <div className="tiles">
        <Tile label="Days since it began" value={w.days.toLocaleString()} note={w.began} />
        {u && <Tile label="Deaths recorded (UCDP)" value={big(u.deaths)} note={`range ${big(u.low)}–${big(u.high)}; ${big(u.last12)} in the last 12 months`} />}
        {a && <Tile label="Deaths recorded (ACLED)" value={big(a.deaths)} note={`${big(a.last12)} in the last 12 months; to ${a.last}`} />}
        {displaced > 0 && <Tile label="People displaced (UNHCR)" value={big(displaced)} note="inside the country and refugees abroad, all causes" />}
      </div>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Which way it is heading</h3>
        <HeadingBar h={w.heading} />
      </div>
      <WarUpdates war={id} names={Object.fromEntries(w.countries.map((c, i) => [c, w.country_names[i]]))} />
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Sides and backers</h3>
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${Math.min(3, w.sides.length)}, minmax(0, 1fr))`, gap: 12 }}>
          {w.sides.map((s, i) => (
            <div key={s.name} style={{ borderLeft: `4px solid ${SIDE_COLORS[i] ?? "#868e96"}`, paddingLeft: 10 }}>
              <b>{s.entity ? <Link href={`/entity/${s.entity}`}>{s.name}</Link> : s.name}</b>
              {s.backers.length ? (
                <ul className="small" style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                  {s.backers.map((b) => (
                    <li key={b.who}>{b.entity ? <Link href={`/entity/${b.entity}`}>{b.name}</Link> : b.name}: {b.how.join(", ") || "backs it"}
                      {b.alleged ? <span className="muted"> (alleged)</span> : null}</li>))}
                </ul>) : <p className="small muted" style={{ margin: "6px 0 0" }}>No outside backers listed.</p>}
            </div>))}
        </div>
        {w.others.length > 0 && <p className="small" style={{ marginBottom: 0 }}>Also involved: {w.others.map((o) => `${o.name}${o.role ? ` (${o.role})` : ""}`).join(" · ")}</p>}
      </div>
      <div className="grid-2" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.4fr) minmax(0, 1fr)", gap: 12 }}>
        <div className="card" style={{ marginTop: 0 }}>
          <h3 style={{ marginTop: 0 }}>Where the fighting is, last 12 months</h3>
          <div className="map-box" style={{ height: 340 }}>
            <WorldMap fill values={[]} unit="" decimals={0} diverging={false} hideScale onPick={(iso) => router.push(`/entity/${iso}`)}
              marks={marks} outlines={outlines} onMap={fit} pictures={false}
              legend={w.sides.map((s, i) => ({ label: `${s.name} and backers`, color: SIDE_COLORS[i] ?? "#868e96", shape: "outline" as const }))} />
          </div>
          <p className="caption">Dots: located events with deaths (bigger: more), UCDP and ACLED. Outlines: each side and its backers in that side&apos;s colour.</p>
        </div>
        <div className="card" style={{ marginTop: 0 }}>
          <h3 style={{ marginTop: 0 }}>Worst-hit places, last 12 months</h3>
          {w.places.length ? (
            <table className="summary-table small"><thead><tr><th>Place</th><th className="num">Deaths</th><th className="num">Events</th></tr></thead>
              <tbody>{w.places.map((p) => <tr key={`${p.entity_id}${p.place}`}><td>{p.place}</td><td className="num">{p.deaths.toLocaleString()}</td><td className="num">{p.events.toLocaleString()}</td></tr>)}</tbody></table>
          ) : <p className="muted small">No located events in the last 12 months.</p>}
          {w.displaced.length > 0 && <>
            <h3>People displaced</h3>
            <table className="summary-table small"><thead><tr><th>Country</th><th className="num">Inside the country</th><th className="num">Refugees abroad</th></tr></thead>
              <tbody>{w.displaced.map((d) => <tr key={d.entity_id}><td>{d.name}</td><td className="num">{d.idps ? `${big(d.idps.value)} (${d.idps.year})` : "–"}</td>
                <td className="num">{d.refugees_from ? `${big(d.refugees_from.value)} (${d.refugees_from.year})` : "–"}</td></tr>)}</tbody></table>
            <p className="caption">UNHCR, all causes, the whole country.</p></>}
        </div>
      </div>
      {w.months.length > 0 && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Deaths by month</h3>
          <EChart option={months} height={260} label={`Deaths by month: ${w.name}`} />
          <p className="caption">UCDP and ACLED count differently and are shown apart; UCDP&apos;s newest months are its early (candidate) counts.</p>
        </div>
      )}
      <p className="caption">
        {w.tracker && <><Link href={`/wars?tab=trackers&war=${w.tracker}`}>War tracker: equipment lost and ground held</Link> · </>}
        {w.countries.map((c, i) => <span key={c}>{i ? " · " : ""}<Link href={`/entity/${c}`}>{w.country_names[i]}</Link></span>)}
        {w.links.map((l) => <span key={l.url}> · <a href={l.url} target="_blank" rel="noreferrer">{l.title}</a></span>)}
        . Sides and backers typed into the app (checked {w.checked_until}); every figure is from the app&apos;s own data.
      </p>
    </Grid>
  );
}

export default function CurrentWars() {
  const router = useRouter();
  const params = useSearchParams();
  const pick = params.get("c");
  const [list, setList] = useState<WarSummary[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [region, setRegion] = useState("");
  const [kind, setKind] = useState("");
  const [sort, setSort] = useState<"deaths" | "heading" | "days">("deaths");
  const [updates, setUpdates] = useState<NewsdeskUpdate[] | null>(null);
  useEffect(() => { geo.wars().then((d) => setList(d.conflicts)).catch((e) => setErr(String(e.message || e))); }, []);
  // Newsdesk's war updates (unchecked Telegram posts, last 24 hours), counted per war by its countries.
  useEffect(() => { api.newsdeskUpdates({ limit: 300 }).then((d) => setUpdates(d.ok && !d.off ? d.updates : null)).catch(() => setUpdates(null)); }, []);
  const go = (c: string | null) => router.replace(c ? `/wars?c=${c}` : "/wars", { scroll: false });
  if (pick) return <Profile id={pick} onBack={() => go(null)} />;
  if (err) return <p className="error">{err}</p>;
  if (!list) return <p className="muted">Loading the current wars…</p>;
  const last12 = (w: WarSummary) => Math.max(w.deaths.ucdp?.last12 ?? 0, w.deaths.acled?.last12 ?? 0);
  const order = { escalating: 0, "about the same": 1, calming: 2 } as Record<string, number>;
  const shown = list.filter((w) => (!region || w.region === region) && (!kind || w.kind === kind))
    .sort((a, b) => sort === "deaths" ? last12(b) - last12(a) : sort === "days" ? b.days - a.days
      : (order[a.heading.word ?? ""] ?? 3) - (order[b.heading.word ?? ""] ?? 3) || last12(b) - last12(a));
  const regions = [...new Set(list.map((w) => w.region ?? ""))].filter(Boolean).sort();
  const kinds = [...new Set(list.map((w) => w.kind))];
  const counts = { escalating: list.filter((w) => w.heading.word === "escalating").length, calming: list.filter((w) => w.heading.word === "calming").length };
  return (
    <Grid>
      <div className="title-row">
        <h1 style={{ margin: 0 }}>Current wars</h1>
        <span className="muted small">{list.length} wars and insurgencies · {counts.escalating} escalating, {counts.calming} calming</span>
      </div>
      <div className="row wrap" style={{ gap: 10 }}>
        <label className="small">Region <select value={region} onChange={(e) => setRegion(e.target.value)}><option value="">All</option>{regions.map((r) => <option key={r}>{r}</option>)}</select></label>
        <label className="small">Kind <select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All</option>{kinds.map((k) => <option key={k} value={k}>{list.find((w) => w.kind === k)?.kind_label}</option>)}</select></label>
        <div className="seg" role="group" aria-label="Sort">
          {([["deaths", "Deadliest"], ["heading", "Escalating first"], ["days", "Longest"]] as const).map(([k, l]) => (
            <button key={k} className={sort === k ? "on" : ""} aria-pressed={sort === k} onClick={() => setSort(k)}>{l}</button>))}
        </div>
      </div>
      <div style={{ overflowX: "auto" }}>
        <table className="summary-table">
          <thead><tr><th>War</th><th>Kind</th><th>Where</th><th className="num">Days</th><th className="num" title="The larger of UCDP's and ACLED's count for the last 12 months">Deaths, last 12 months</th><th>Heading</th>{updates && <th title="Newsdesk's war updates naming the war's countries: unchecked Telegram posts of the last 24 hours (▲ escalation, ▼ calming)">News, 24 h</th>}<th>Sides</th></tr></thead>
          <tbody>{shown.map((w) => (
            <tr key={w.id}>
              <td><button className="link" style={{ textAlign: "left" }} onClick={() => go(w.id)}>{w.name}</button></td>
              <td className="small">{w.kind_label}</td>
              <td className="small">{w.country_names.join(", ")}</td>
              <td className="num">{w.days.toLocaleString()}</td>
              <td className="num">{last12(w) ? last12(w).toLocaleString() : <span className="muted">–</span>}</td>
              <td><HeadingChip h={w.heading} /></td>
              {updates && <td><UpdateCounts n={countUpdates(updates, w.countries)} /></td>}
              <td className="small">{w.sides.map((s) => s.name).join(" vs ")}</td>
            </tr>))}</tbody>
        </table>
      </div>
      <p className="caption">What each war is and who backs whom is typed into the app; deaths, events and the heading are worked out from UCDP and ACLED
        (four weeks against the four before), beside CrisisWatch on each war&apos;s page. Countries with more than one war count only events inside that war&apos;s area.
        {updates && <> News, 24 h: Newsdesk&apos;s war updates (unchecked Telegram posts) naming the war&apos;s countries, so a country with two wars counts its posts in both.</>}</p>
    </Grid>
  );
}
