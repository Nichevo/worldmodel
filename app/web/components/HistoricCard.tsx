"use client";

import { Fragment, useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { openAsk } from "@/lib/ai";
import { api, type HistoricPhoto, type HistoricPhotos, type HistoricPlace, type Wikipedia } from "@/lib/api";
import { HISTORIC_COLOURS, HISTORIC_RUIN } from "@/lib/layers";
import { yl } from "@/lib/long";

const TONE: Record<string, string> = { ok: "var(--good, #2f7d55)", partly: "var(--warn, #b26a00)", no: "var(--bad, #c0392b)", unknown: "var(--muted)" };
const STATE_WORD = { standing: "Standing", ruin: "A ruin", gone: "Demolished or destroyed" } as const;

// A castle, fort, palace, pā or other historic place, clicked on a map: its photos from Wikimedia
// Commons by the date taken (then and now), when it was built (Wikidata and OpenStreetMap side by
// side), its state over time, whether it can be visited (from the map's tags, never guessed), its
// heritage listing, the Wikipedia introduction and links. year: the World-in-year map's year, if any.
// onOutline: an outline read from OpenStreetMap for a place the refresh has not reached yet.
export default function HistoricCard({ id, year, onOutline }: { id: string; year?: number | null; onOutline?: (g: GeoJSON.Geometry | null) => void }) {
  const [p, setP] = useState<HistoricPlace | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ph, setPh] = useState<HistoricPhotos | null>(null);
  const [big, setBig] = useState<HistoricPhoto | null>(null);
  const [wiki, setWiki] = useState<Wikipedia | null>(null);
  useEffect(() => {
    let live = true;
    setP(null); setPh(null); setBig(null); setWiki(null); setErr(null);
    api.historicPlace(id).then((d) => {
      if (!live) return;
      setP(d);
      if (d.wiki) api.longEventWikipedia(d.wiki).then((w) => live && setWiki(w)).catch(() => {});
      if (!d.has_outline && d.osm && onOutline) api.historicOutline(id).then((o) => live && onOutline(o.geometry)).catch(() => {});
    }).catch(() => live && setErr("Could not read this place."));
    api.historicPhotos(id).then((d) => live && setPh(d)).catch(() => live && setPh({ photos: [], note: "Photos could not be read." }));
    return () => { live = false; onOutline?.(null); };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <p className="small muted">{err}</p>;
  if (!p) return <p className="small muted">Loading…</p>;
  const colour = HISTORIC_COLOURS[p.kind] ?? HISTORIC_COLOURS.building;
  const built = p.built[0]?.year ?? null;
  const main = big ?? ph?.main ?? ph?.photos[0] ?? null;
  const strip = (ph?.photos ?? []).filter((x) => x.file !== main?.file).slice(-6).reverse();
  const intro = wiki?.page?.extract ? wiki.page.extract.split(/\n/)[0] : null;
  const thenNow = ph?.then && ph?.now && ph.then.file !== ph.now.file && (ph.now.year ?? 0) - (ph.then.year ?? 0) >= 5 ? [ph.then, ph.now] : null;
  return (
    <div className="historic-card">
      <p className="small" style={{ margin: "0 0 4px", display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <span style={{ color: colour }}><i className="dot" style={{ background: p.state === "ruin" ? HISTORIC_RUIN : colour }} /> {p.kind_word}</span>
        {p.cls && p.cls.toLowerCase() !== p.kind_word.toLowerCase() && <span className="muted">({p.cls})</span>}
        {p.zh && <span lang="zh">{p.zh}</span>}
        <span className="spacer" />
        <span className="pill-tone" style={{ color: TONE[p.visit.tone], borderColor: TONE[p.visit.tone] }}>{p.visit.label}</span>
        <CardAsk onAsk={() => openAsk({ title: p.name, parts: [
          { key: "description", kind: "description", label: "What this is", text: `${p.kind_word}${p.cls ? ` (${p.cls})` : ""}, ${STATE_WORD[p.state].toLowerCase()}` },
          { key: "data", kind: "data", label: "What is known", text: [
            p.built.map((b) => `built ${yl(b.year)} (${b.source}${b.how ? `, ${b.how}` : ""})`).join("; "),
            p.gone_y ? `gone ${yl(p.gone_y)}` : "", p.ruin_y ? `a ruin from ${yl(p.ruin_y)}` : "",
            p.desig?.length ? `listed: ${p.desig.join("; ")}` : "", `visiting: ${p.visit.label}`,
            ...p.visit.details.map(([k, v]) => `${k}: ${v}`), intro ?? ""].filter(Boolean).join(". ") },
        ] })} />
      </p>
      {main ? (
        <figure className="historic-photo">
          <a href={main.page ?? undefined} target="_blank" rel="noreferrer"><img src={main.thumb} alt={p.name} loading="lazy" /></a>
          <figcaption className="small muted">{main.date ?? (main.year ? String(main.year) : "Date not given")}
            {main.by ? ` · ${main.by}` : ""}{main.licence ? ` · ${main.licence}` : ""} · Wikimedia Commons</figcaption>
        </figure>
      ) : <p className="small muted">{ph ? ph.note ?? "No photos." : "Finding photos…"}</p>}
      {strip.length > 0 && (
        <div className="historic-strip" aria-label="More photos, newest first">
          {strip.map((x) => (
            <button key={x.file} className="historic-thumb" onClick={() => setBig(x)} title={`${x.date ?? x.year ?? "Undated"}${x.by ? ` · ${x.by}` : ""}`}>
              <img src={x.thumb} alt="" loading="lazy" /><span>{x.year ?? "?"}</span>
            </button>
          ))}
        </div>
      )}
      {thenNow && (
        <p className="small" style={{ margin: "4px 0" }}>
          <button className="link small" onClick={() => setBig(thenNow[0])}>Then: {thenNow[0].year}</button> ·{" "}
          <button className="link small" onClick={() => setBig(thenNow[1])}>Now: {thenNow[1].year}</button>
          <span className="muted"> (oldest and newest dated photos{ph?.count ? ` of ${ph.count}` : ""})</span>
        </p>
      )}
      <StateStrip p={p} year={year ?? null} colour={colour} />
      <dl className="historic-facts small">
        <dt>Built</dt>
        <dd>{p.built.length ? p.built.map((b, i) => <span key={b.source}>{i ? " · " : ""}{yl(b.year)} <span className="muted">({b.source}{b.how && b.how !== "inception" ? `, ${b.how}` : ""}{b.text && b.text !== String(b.year) ? `: "${b.text}"` : ""})</span></span>)
          : <span className="muted">Not known: it shows on today&apos;s map but not on the timeline</span>}</dd>
        <dt>Now</dt><dd>{STATE_WORD[p.state]}{p.gone_y ? ` (${yl(p.gone_y)})` : ""}{p.ruin_y ? ` (a ruin from ${yl(p.ruin_y)})` : ""}</dd>
        {p.visit.details.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}
        {p.desig?.length ? <><dt>Listed</dt><dd>{p.desig.join("; ")}{p.nz ? ` (no. ${p.nz})` : ""}</dd></> : p.nz ? <><dt>Listed</dt><dd>Heritage New Zealand List no. {p.nz}</dd></> : null}
        {p.list_code && <><dt>List no.</dt><dd>{p.list_code}{p.list_kind ? <span className="muted"> ({p.list_kind})</span> : null}</dd></>}
        {p.era && <><dt>Era listed</dt><dd>{p.era_en ? `${p.era_en} ` : ""}<span className="muted">({p.era})</span></dd></>}
      </dl>
      {p.visit.tone !== "unknown" && <p className="small muted" style={{ margin: "2px 0" }}>Visiting details are from OpenStreetMap; check the official site before you go.</p>}
      {intro && <p className="small">{intro.length > 500 ? `${intro.slice(0, 497)}…` : intro}</p>}
      <p className="small historic-links">{p.links.map((l, i) => <span key={l.href}>{i ? " · " : ""}<a href={l.href} target="_blank" rel="noreferrer">{l.label}</a></span>)}</p>
      {built !== null && year !== null && year !== undefined && year < built && <p className="small muted">Not yet built in {yl(year)}.</p>}
    </div>
  );
}

// Built, a ruin, gone: a bar from the year built to today, with the map's year marked.
function StateStrip({ p, year, colour }: { p: HistoricPlace; year: number | null; colour: string }) {
  const start = p.built.length ? Math.min(...p.built.map((b) => b.year)) : null;
  if (start === null) return null;
  const end = new Date().getFullYear();
  const span = Math.max(1, end - start);
  const at = (y: number) => `${Math.max(0, Math.min(100, ((y - start) / span) * 100))}%`;
  const stop = p.gone_y ?? end;
  const ruinFrom = p.ruin_y;
  return (
    <div className="historic-life" aria-label={`Built ${yl(start)}${p.gone_y ? `, gone ${yl(p.gone_y)}` : ""}`}>
      <div className="bar">
        <div style={{ left: 0, width: at(stop), background: colour }} />
        {ruinFrom !== null && <div style={{ left: at(ruinFrom), width: `calc(${at(stop)} - ${at(ruinFrom)})`, background: HISTORIC_RUIN }} />}
        {year !== null && year >= start && year <= end && <i style={{ left: at(year) }} title={`Map year ${yl(year)}`} />}
      </div>
      <div className="small muted ends"><span>{yl(start)}</span><span>{p.gone_y ? `gone ${yl(p.gone_y)}` : p.state === "ruin" && !p.ruin_y ? "a ruin today" : "today"}</span></div>
    </div>
  );
}
