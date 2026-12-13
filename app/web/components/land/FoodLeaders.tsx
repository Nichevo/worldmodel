"use client";

// Land > Who grows the most: every food FAOSTAT counts as one bubble, sized by how much the top producer
// makes (or its share of the world), placed over that country on a Pacific-centred map or grouped by
// region. Beside it: a card for the picked food (top ten, New Zealand's place, who led each year), how
// many foods each country leads, and New Zealand's podium places. Year slider with play; PNG export.

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { openAsk } from "@/lib/ai";
import { fileName, saveUrl } from "@/lib/download";
import {
  amount, clustersFor, food, type FoodHistory, type FoodItem, type FoodKind, type FoodLeaders, type FoodPer, type FoodPodium,
  type Layout, MAP_BOX, type MapCountry, mapCountries, mapLayout, regionLayout,
} from "@/lib/food";
import { countryShapes } from "@/lib/geo";
import { svgPng } from "@/lib/svgpic";

type Mode = "map" | "regions";
type Size = "amount" | "share" | "person";
const KINDS: [FoodKind, string][] = [["crop", "Crops"], ["animal", "Farm animal products"], ["made", "Made foods"], ["live", "Live animals"], ["all", "All foods"]];
const RUN_GREYS = ["#495057", "#868e96", "#343a40", "#adb5bd", "#5c6b73"];
const HOME_INK = "#000";

function shortName(n: string, r: number): string {
  return n.length > 12 && r < 40 ? `${n.slice(0, 10)}…` : n;
}

export default function FoodLeaders() {
  const [kind, setKind] = useState<FoodKind>("crop");
  const [size, setSize] = useState<Size>("amount");
  const [mode, setMode] = useState<Mode>("map");
  const [fam, setFam] = useState("all");
  const [year, setYear] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  const [d, setD] = useState<FoodLeaders | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [podium, setPodium] = useState<FoodPodium | null>(null);
  const [history, setHistory] = useState<FoodHistory | null>(null);
  const [shapes, setShapes] = useState<Map<string, MapCountry> | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const per: FoodPer = size === "person" ? "person" : "total";

  useEffect(() => {
    let live = true;
    setError(null);
    food.leaders(kind, year, per).then((r) => { if (live) setD(r); }).catch((e) => { if (live) setError(String(e.message || e)); });
    return () => { live = false; };
  }, [kind, year, per]);
  useEffect(() => { food.podium().then(setPodium).catch(() => setPodium(null)); }, []);
  useEffect(() => {
    countryShapes().then((fc) => setShapes(new Map(mapCountries(fc).map((c) => [c.iso, c])))).catch(() => setShapes(new Map()));
  }, []);

  // play: step through the years, then stop on the latest
  useEffect(() => {
    if (!playing || !d?.years.length) return;
    const ys = d.years;
    const t = setTimeout(() => {
      const at = year === null ? ys.length - 1 : ys.indexOf(year);
      if (at < 0 || at >= ys.length - 1) { setPlaying(false); setYear(null); return; }
      setYear(ys[at + 1]);
    }, 650);
    return () => clearTimeout(t);
  }, [playing, year, d]);

  const shown = useMemo(() => (d ? d.items.filter((i) => fam === "all" || i.family === fam) : []), [d, fam]);
  const perPerson = d?.per === "person";
  const unit = d?.unit ?? "t";
  const region = (iso: string) => d?.countries[iso]?.region ?? "Other";
  const cname = (iso: string) => d?.countries[iso]?.name ?? history?.countries[iso]?.name ?? iso;
  const fmt = (v: number, i?: FoodItem) => amount(v, i ? (i.kind === "live" ? "head" : "t") : unit, perPerson);

  const layout: Layout | null = useMemo(() => {
    if (!d || (mode === "map" && !shapes)) return null;
    const sizeOf = (i: FoodItem) => (size === "share" ? i.top[0].total / i.world : i.top[0].value);
    const { clusters, maxR } = clustersFor(shown, sizeOf, d.home);
    return mode === "map" ? mapLayout(clusters, shapes!, (iso) => d.countries[iso]?.region ?? "Other")
      : regionLayout(clusters, maxR, (iso) => d.countries[iso]?.region ?? "Other");
  }, [d, shown, size, mode, shapes]);

  const item = shown.find((i) => i.id === picked) ?? [...shown].sort((a, b) => b.world - a.world)[0] ?? null;
  useEffect(() => {
    if (!item) { setHistory(null); return; }
    let live = true;
    food.item(item.id, item.kind === "live").then((h) => { if (live) setHistory(h); }).catch(() => { if (live) setHistory(null); });
    return () => { live = false; };
  }, [item?.id, item?.kind]);  // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <div className="card"><p className="error">{error}</p></div>;
  if (!d) return <div className="card"><p className="muted">Loading…</p></div>;
  if (!d.items.length && !d.years.length) {
    return <div className="card"><p>No food production figures yet. They come with <code>.\refresh.bat</code>: FAOSTAT&apos;s production file
      now keeps every crop, farm animal product, made food and farm animal count.</p></div>;
  }

  const colour = (f: string) => d.families[f]?.colour ?? "#888";
  const famIds = Object.keys(d.families).filter((f) => d.items.some((i) => i.family === f));
  const shownYear = year ?? Math.max(0, ...d.items.map((i) => i.year));
  const counts = new Map<string, number>();
  for (const i of shown) counts.set(i.top[0].id, (counts.get(i.top[0].id) ?? 0) + 1);
  const tally = [...counts].sort((a, b) => b[1] - a[1]).slice(0, 10);
  if (!tally.some(([iso]) => iso === d.home)) tally.push([d.home, counts.get(d.home) ?? 0]);
  const tallyMax = tally[0]?.[1] || 1;
  const homeName = cname(d.home);
  const sizeWord = size === "share" ? "share of world" : perPerson ? (unit === "head" ? "animals per person" : "tonnes per person")
    : unit === "head" ? "number of animals" : "tonnes";

  const pickItem = (id: string) => setPicked(id);
  const savePicture = async () => {
    if (!svg.current) return;
    const title = `Who grows the most: ${KINDS.find((k) => k[0] === kind)?.[1].toLowerCase()}, ${shownYear}`;
    const png = await svgPng(svg.current, title, `Each bubble is one ${kind === "live" ? "kind of farm animal" : "food"}, placed with the country that ${kind === "live" ? "keeps" : "produces"} the most; size = ${sizeWord}.`,
      ["Source: FAOSTAT (FAO)"]);
    saveUrl(png, `${fileName("who-grows-the-most", kind, shownYear)}.png`);
  };
  const ask = () => openAsk({ title: "Who grows the most of each food", page: "/land?tab=food", parts: [{ key: "data", kind: "data",
    label: `Top producer of each ${kind === "live" ? "farm animal" : "food"} (${shownYear})`,
    text: shown.slice(0, 120).map((i) => `${i.name}: ${cname(i.top[0].id)} ${fmt(i.top[0].value, i)} (${Math.round(i.top[0].total / i.world * 100)}% of world)`
      + (i.home ? `; ${homeName} #${i.home.rank}` : "")).join("\n") }] });

  const px = layout?.px ?? 1;
  const fsBubble = (r: number) => Math.min(r * 0.34, 12 * px);

  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "flex-start" }}>
      <div className="card" style={{ minWidth: 0, flex: "1 1 640px" }}>
        <div className="card-head">
          <h3>Who grows the most of each {kind === "live" ? "farm animal" : "food"}</h3>
          <span className="chips-row small">
            <button className="small" onClick={savePicture} title="Save this picture as a PNG">Save picture</button>
            <CardAsk onAsk={ask} />
          </span>
        </div>
        <div className="chips-row small" style={{ flexWrap: "wrap", gap: 8 }}>
          <span className="seg small" role="group" aria-label="Layout">
            {([["map", "Over the map"], ["regions", "Grouped by region"]] as [Mode, string][]).map(([m, l]) =>
              <button key={m} className={mode === m ? "on" : ""} aria-pressed={mode === m} onClick={() => setMode(m)}>{l}</button>)}
          </span>
          <span className="seg small" role="group" aria-label="What to show">
            {KINDS.map(([k, l]) => <button key={k} className={kind === k ? "on" : ""} aria-pressed={kind === k}
              onClick={() => { setKind(k); setFam("all"); setPicked(null); }}>{l}</button>)}
          </span>
          <span className="seg small" role="group" aria-label="Bubble size">
            {([["amount", kind === "live" ? "Number of animals" : "Tonnes"], ["share", "Share of world"], ["person", "Per person"]] as [Size, string][]).map(([s, l]) =>
              <button key={s} className={size === s ? "on" : ""} aria-pressed={size === s} onClick={() => setSize(s)}
                title={s === "person" ? "Ranked per person, among countries of a million people or more" : undefined}>{l}</button>)}
          </span>
        </div>
        <div className="chips-row small" style={{ flexWrap: "wrap", gap: 6, marginTop: 8 }}>
          <button className={`chip${fam === "all" ? " on" : ""}`} aria-pressed={fam === "all"} onClick={() => setFam("all")}>All {d.items.length}</button>
          {famIds.map((f) => (
            <button key={f} className={`chip${fam === f ? " on" : ""}`} aria-pressed={fam === f} onClick={() => setFam(fam === f ? "all" : f)}>
              <i style={{ display: "inline-block", width: 10, height: 10, borderRadius: 5, background: colour(f), marginRight: 4 }} />
              {d.families[f].name} {d.items.filter((i) => i.family === f).length}
            </button>
          ))}
        </div>
        {d.years.length > 1 ? (
          <div className="chips-row small" style={{ marginTop: 8, gap: 8 }}>
            <button className="small" onClick={() => { if (!playing && year === null) setYear(d.years[0]); setPlaying(!playing); }}>
              {playing ? "Pause" : "Play"}</button>
            <input type="range" min={0} max={d.years.length - 1} value={year === null ? d.years.length - 1 : Math.max(0, d.years.indexOf(year))}
              onChange={(e) => { setPlaying(false); const y = d.years[Number(e.target.value)]; setYear(y === d.years[d.years.length - 1] ? null : y); }}
              style={{ flex: 1, minWidth: 160 }} aria-label="Year" />
            <b style={{ minWidth: 48 }}>{year ?? "Latest"}</b>
            {year !== null ? <button className="small" onClick={() => { setPlaying(false); setYear(null); }}>Latest</button> : null}
          </div>
        ) : null}
        {layout ? (
          <svg ref={svg} viewBox={layout.box.map((v) => v.toFixed(2)).join(" ")} style={{ width: "100%", height: "auto", display: "block", marginTop: 8,
            background: "#fff", fontFamily: "inherit" }} role="img" aria-label="Bubbles, one per food, placed with the top producer">
            {mode === "map" && shapes ? (
              <g>
                {[...shapes.values()].map((c) => {
                  const lead = layout.clusters.some((k) => k.iso === c.iso && !k.empty), home = c.iso === d.home;
                  return <path key={c.iso} d={c.d} fill={lead ? "#c3cbd0" : home ? "#cfd5d9" : "#eceff1"}
                    stroke={home ? HOME_INK : "#fff"} strokeWidth={home ? 0.6 : 0.25} />;
                })}
              </g>
            ) : null}
            {layout.regions.map((g) => (
              <g key={g.name}>
                <circle cx={g.x} cy={g.y} r={g.r} fill="#f4f6f7" stroke="#dde2e5" strokeWidth={px} />
                <text x={g.x} y={g.y - g.r - 14 * px * 0.4} textAnchor="middle" fontSize={14 * px} fontWeight={700} fill="#3b464d">{g.name}</text>
              </g>
            ))}
            {mode === "regions" ? layout.clusters.map((c) => (
              <circle key={c.iso} cx={c.x} cy={c.y} r={c.r} fill="#fff" stroke={c.iso === d.home ? HOME_INK : "#cfd6da"}
                strokeWidth={(c.iso === d.home ? 3 : 1) * px}><title>{cname(c.iso)}{c.empty ? ": top producer of nothing in this view" : `: top for ${c.bubbles.length}`}</title></circle>
            )) : null}
            {layout.bubbles.map((b) => {
              const on = item?.id === b.item.id, fs = fsBubble(b.r), show = b.r / px > 17;
              return (
                <g key={b.item.id} onClick={() => pickItem(b.item.id)} style={{ cursor: "pointer" }}>
                  <circle cx={b.x} cy={b.y} r={b.r} fill={colour(b.item.family)} stroke={on ? "#000" : "#fff"} strokeWidth={(on ? 2.4 : 0.8) * px}>
                    <title>{`${b.item.name}: ${fmt(b.item.top[0].value, b.item)} (${Math.round(b.item.top[0].total / b.item.world * 100)}% of world), ${cname(b.iso)}`}</title>
                  </circle>
                  {show ? <text x={b.x} y={b.y + fs * 0.35} textAnchor="middle" fontSize={fs} fill="#fff" fontWeight={600} pointerEvents="none">{shortName(b.item.name, b.r / px)}</text> : null}
                </g>
              );
            })}
            {layout.labels.map((l) => {
              const c = layout.clusters.find((k) => k.iso === l.iso)!, home = l.iso === d.home;
              if (l.size / px < (mode === "map" ? 13 : 24) && !home) return null;
              const fs = mode === "map" ? Math.max(9.5 * px, Math.min(12.5 * px, l.size * 0.22)) : Math.max(10.5 * px, Math.min(13 * px, l.size * 0.25));
              const y = mode === "map" ? Math.max(MAP_BOX[1] + fs, l.y - fs * 0.3) : l.y - fs * 0.3;
              const text = cname(l.iso) + (c.empty ? " (leads none here)" : kind === "live" || size !== "amount" ? ` · ${c.bubbles.length}` : ` ${amount(c.total, unit)}`);
              return <text key={l.iso} x={l.x} y={y} textAnchor="middle" fontSize={fs} fontWeight={home ? 800 : 600} fill="#1c2226"
                stroke="#fff" strokeWidth={3 * px} paintOrder="stroke" pointerEvents="none">{text}</text>;
            })}
          </svg>
        ) : <p className="muted">Drawing…</p>}
        <p className="caption">
          Each bubble is one {kind === "live" ? "kind of farm animal" : "food"}, placed with the country that {kind === "live" ? "keeps" : "produces"} the most of it
          ({shownYear}{year === null ? ", or each item's latest year" : ""}); bubble area = {sizeWord}{perPerson ? ", among countries of a million people or more" : ""}.
          {mode === "map" ? " Countries leading at least one are shaded darker; New Zealand is outlined." : ""} Click a bubble to open it.
          China is FAO&apos;s China figure (mainland with Taiwan, Hong Kong and Macao). Source: FAOSTAT (FAO), production of crops and livestock products.
        </p>
      </div>

      <aside style={{ display: "flex", flexDirection: "column", gap: 16, flex: "0 1 340px", minWidth: 280 }}>
        {item ? <ItemCard item={item} history={history} home={d.home} cname={cname} colour={colour(item.family)} fmt={(v) => fmt(v, item)}
          options={shown} onPick={pickItem} perPerson={perPerson} /> : null}
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Who leads the most {kind === "live" ? "kinds" : "foods"}</h3>
          <p className="small muted" style={{ marginTop: 0 }}>How many {kind === "live" ? "kinds of animal" : "foods"} in this view each country is top for.</p>
          {tally.map(([iso, n]) => (
            <div key={iso} className="small" style={{ display: "grid", gridTemplateColumns: "110px 1fr 28px", gap: 6, alignItems: "center", fontWeight: iso === d.home ? 700 : 400 }}>
              <span>{cname(iso)}</span>
              <span style={{ display: "block", height: 12, borderRadius: 2, background: iso === d.home ? HOME_INK : "#5c7080", width: `${Math.max(n ? 2 : 0.5, n / tallyMax * 100)}%` }} />
              <span style={{ textAlign: "right" }}>{n}</span>
            </div>
          ))}
        </div>
        {podium ? (
          <div className="card" style={{ border: `2px solid ${HOME_INK}` }}>
            <h3 style={{ marginTop: 0 }}>{podium.name}&apos;s podium places</h3>
            <p className="small muted" style={{ marginTop: 0 }}>Every food or farm animal where {podium.name} is in the world&apos;s top five (latest year). Click one to open it.</p>
            {podium.rows.length ? podium.rows.map((r) => (
              <button key={`${r.kind}-${r.id}`} onClick={() => { setKind(r.kind as FoodKind); setFam("all"); setSize("amount"); setPicked(r.id); }}
                style={{ display: "grid", gridTemplateColumns: "28px 1fr 80px", gap: 6, width: "100%", textAlign: "left", background: "none", border: "none",
                  borderBottom: "1px solid var(--border, #eef0f2)", padding: "6px 0", color: "inherit", cursor: "pointer" }}>
                <b>#{r.rank}</b><span>{r.name}</span><span className="muted" style={{ textAlign: "right" }}>{amount(r.value, r.unit)}</span>
              </button>
            )) : <p className="small muted">None in the top five.</p>}
          </div>
        ) : null}
      </aside>
    </div>
  );
}

function ItemCard({ item, history, home, cname, colour, fmt, options, onPick, perPerson }: {
  item: FoodItem; history: FoodHistory | null; home: string; cname: (iso: string) => string; colour: string; fmt: (v: number) => string;
  options: FoodItem[]; onPick: (id: string) => void; perPerson: boolean;
}) {
  const max = item.top[0]?.value || 1;
  const rows = item.top.map((t, i) => ({ rank: i + 1, iso: t.id, v: t.value }));
  if (item.home && item.home.rank > rows.length) rows.push({ rank: item.home.rank, iso: home, v: item.home.value });
  const h = history?.id === item.id ? history : null;
  const y0 = h?.runs[0]?.from ?? item.year, y1 = (h?.runs.at(-1)?.to ?? item.year) + 1, span = Math.max(1, y1 - y0);
  const lastLeader = h?.runs.at(-1)?.id;
  const sorted = [...options].sort((a, b) => a.name.localeCompare(b.name));
  const live = item.kind === "live";
  return (
    <div className="card">
      <label className="small muted">{live ? "Animal" : "Food"}{" "}
        <select value={item.id} onChange={(e) => onPick(e.target.value)} style={{ maxWidth: 220 }}>
          {sorted.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
        </select>
      </label>
      <h3 style={{ margin: "8px 0 2px" }}><i style={{ display: "inline-block", width: 12, height: 12, borderRadius: 6, background: colour, marginRight: 6 }} />{item.name}</h3>
      <p className="small" style={{ marginTop: 0 }}>
        World {amount(item.world, live ? "head" : "t")} in {item.year}; {cname(item.top[0].id)} {live ? "keeps" : "makes"} {Math.round(item.top[0].total / item.world * 100)}%.
        {" "}{item.count} countries {live ? "keep them" : "grow or make it"}.
      </p>
      {rows.map((r) => (
        <div key={r.iso} className="small" style={{ display: "grid", gridTemplateColumns: "30px 96px 1fr 86px", gap: 6, alignItems: "center",
          fontWeight: r.iso === home ? 700 : 400, borderTop: r.rank > 10 ? "1px dashed #ccc" : undefined }}>
          <span className="muted">#{r.rank}</span><span>{cname(r.iso)}</span>
          <span style={{ display: "block", height: 10, borderRadius: 2, width: `${Math.max(0.5, r.v / max * 100)}%`,
            background: r.iso === home ? HOME_INK : r.rank === 1 ? colour : "#aab4bb" }} />
          <span style={{ textAlign: "right" }}>{fmt(r.v)}</span>
        </div>
      ))}
      {!item.home ? <p className="small muted">{cname(home)}: none recorded{perPerson ? " (or too small to rank per person)" : ""}.</p> : null}
      {h && h.runs.length ? (
        <div style={{ marginTop: 10 }}>
          <div className="small muted">Top producer each year since {y0}</div>
          <div style={{ display: "flex", height: 16, borderRadius: 3, overflow: "hidden", marginTop: 4 }}>
            {h.runs.map((u, i) => (
              <span key={`${u.id}-${u.from}`} title={`${cname(u.id)} ${u.from}–${u.to}`} style={{ width: `${(u.to + 1 - u.from) / span * 100}%`,
                background: u.id === home ? HOME_INK : u.id === lastLeader ? colour : RUN_GREYS[i % RUN_GREYS.length] }} />
            ))}
          </div>
          <div className="small" style={{ marginTop: 4 }}>
            {h.runs.length === 1 ? `${cname(h.runs[0].id)} has led every year.`
              : `${h.runs.filter((u) => u.to - u.from >= 2 || u === h.runs.at(-1)).slice(-4).map((u) => `${cname(u.id)} from ${u.from}`).join(", ")}.`}
          </div>
        </div>
      ) : null}
      <p className="small" style={{ marginBottom: 0 }}>
        <Link href="/land?tab=crops">Top crops by land</Link> · <Link href="/sectors?tab=leaders">Who leads each mineral</Link>
      </p>
    </div>
  );
}
