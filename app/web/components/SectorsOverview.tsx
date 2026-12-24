"use client";

import Link from "next/link";
import { Fragment, useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import PriceDrill from "@/components/PriceDrill";
import { api, type PriceItem, type SectorList, type SectorOverview } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { pctSince, Spark } from "@/components/SectorTiles";
import { change, groupVar, priceName, priceUnit, priceValue } from "@/lib/prices";
import { money } from "@/lib/sectors";
import { dayText } from "@/lib/format";

// The Sectors front page: headline figures, this month's prices, world trade by sector group and where New Zealand
// counts. Every sector, each with its own figures, is the next view in the list.

const ord = (k: number) => {
  const s = ["th", "st", "nd", "rd"], v = k % 100;
  return `${k}${s[(v - 20) % 10] ?? s[v] ?? s[0]}`;
};
function PriceRow({ p, color, open, onOpen }: { p: PriceItem; color: string; open: boolean; onOpen: (id: string) => void }) {
  const c = change(p.y1);
  const places = p.places ?? [];
  const tag = !places.length ? null : p.id.startsWith("anz_") ? "+ NZ$" : `${places.length} places`;
  return (
    <button className={`sx-price${open ? " open" : ""}`} onClick={() => onOpen(p.id)} aria-expanded={open}
      title={`${priceName(p.name)}: ${priceValue(p.value)} ${p.unit}, ${dayText(p.date)}. Ten-year range ${priceValue(p.low10)} to ${priceValue(p.high10)}.`
        + (places.length ? ` Also priced in: ${places.join(", ")}.` : "") + ` Click to ${open ? "fold away" : "see local prices and what each seller gets"}.`}>
      {tag ? (
        <span className="nm two"><span className="t">{priceName(p.name)}</span>
          <span className="muted small">{priceUnit(p.unit)} <span className="sx-places">{tag}</span></span></span>
      ) : <span className="nm">{priceName(p.name)} <span className="muted small">{priceUnit(p.unit)}</span></span>}
      <Spark values={p.spark} w={72} color={color} />
      <span className="v">{priceValue(p.value)}</span>
      <span className={`c ${c.cls}`}>{c.text}</span>
      <span className="sx-range" aria-label={`${p.pos10}% of the way from its ten-year low to its high`}><span style={{ left: `${p.pos10}%` }} /></span>
    </button>
  );
}

export default function SectorsOverview({ list, openPrices, openGroup }: {
  list: SectorList; openPrices: (ids: string[]) => void; openGroup: (group: string) => void }) {
  const [d, setD] = useState<SectorOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [drill, setDrill] = useState<string | null>(null);
  useEffect(() => { api.sectorsOverview().then(setD).catch((e) => setError(String(e.message || e))); }, []);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const wt = d.heads.world_trade;
  const askBoard = () => openAsk({ title: "Commodity prices this month", page: "/sectors",
    parts: [{ key: "data", kind: "data", label: "Price board", text: d.board.map((g) => `${g.name}:\n` + g.items.map((p) =>
      `  ${priceName(p.name)} ${priceValue(p.value)} ${p.unit} (${dayText(p.date)}); a year: ${p.y1 ?? "?"}%; five years: ${p.y5 ?? "?"}%; ten-year range ${priceValue(p.low10)}-${priceValue(p.high10)}`).join("\n")).join("\n") }] });
  const askTrade = () => openAsk({ title: "World goods trade by sector group", page: "/sectors",
    parts: [{ key: "data", kind: "data", label: "Trade by group", text: d.trade_groups.map((g) =>
      `${g.name}: ${money(g.value)} in ${g.year} (${money(g.then)} in ${g.since}); top sellers ${g.top.map((t) => `${t.name} ${t.share}%`).join(", ")}`).join("\n") }] });
  const askNz = () => openAsk({ title: "Where New Zealand counts in world trade", entity: "NZL", page: "/sectors",
    parts: [{ key: "data", kind: "data", label: "New Zealand's biggest world shares", text: d.nz.map((z) =>
      `${z.name} (${z.stage}): ${z.share}% of world exports, ${ord(z.rank)} of ${z.of}, ${z.year}; price over a year ${z.price_y1 ?? "?"}%`).join("\n") }] });
  const maxTrade = Math.max(1, ...d.trade_groups.map((g) => g.value));
  return (
    <>
      <div className="sx-heads">
        {wt ? (
          <div className="card"><span className="lbl">World goods trade</span><span className="big">{money(wt.value).replace("US$ ", "$")}</span>
            <span className="small muted">{wt.year}, {change(pctSince(wt.value, wt.then)).text} since {wt.then_year}</span></div>
        ) : null}
        {d.heads.rises[0] ? (
          <div className="card"><span className="lbl">Biggest price rise this year</span>
            <span className="big">{priceName(d.heads.rises[0].name)} <span className="sx-up">{change(d.heads.rises[0].y1).text}</span></span>
            <span className="small muted">then {d.heads.rises.slice(1).map((p) => `${priceName(p.name).toLowerCase()} ${change(p.y1).text}`).join(", ")}</span></div>
        ) : null}
        {d.heads.falls[0] ? (
          <div className="card"><span className="lbl">Biggest price fall this year</span>
            <span className="big">{priceName(d.heads.falls[0].name)} <span className="sx-down">{change(d.heads.falls[0].y1).text}</span></span>
            <span className="small muted">then {d.heads.falls.slice(1).map((p) => `${priceName(p.name).toLowerCase()} ${change(p.y1).text}`).join(", ")}</span></div>
        ) : null}
        {d.heads.concentrated[0] ? (
          <div className="card"><span className="lbl">Most concentrated</span>
            <span className="big"><Link href={`/sectors/${d.heads.concentrated[0].sector}`}>{d.heads.concentrated[0].name}</Link></span>
            <span className="small muted">{d.heads.concentrated[0].top.name} makes {d.heads.concentrated[0].top.share}% of the world&apos;s {d.heads.concentrated[0].stage.toLowerCase()}</span>
            <a className="small" href="/sectors?tab=leaders">Who leads each mineral</a></div>
        ) : null}
      </div>

      {d.board.length ? (
        <div className="card">
          <div className="card-head">
            <h3>Prices this month <span className="muted small">· line: last five years · bar: where today sits between its ten-year low and high</span> <Help note="sectors_prices" /></h3>
            <span className="chips-row small"><button className="link small" onClick={() => openPrices([])}>All prices</button><CardAsk onAsk={askBoard} /></span>
          </div>
          <div className="sx-board">
            {d.board.map((g) => {
              const color = groupVar(g.sector_group ?? g.id);
              const idx = g.index ? change(g.index.y1) : null;
              return (
                <div key={g.id} style={{ ["--sg" as string]: color }}>
                  <div className="sx-group-head">
                    <span className="dot" />
                    <b>{g.sector_group ? <a href="#" onClick={(e) => { e.preventDefault(); openGroup(g.sector_group!); }}>{g.name}</a> : g.name}</b>
                    {g.index && idx ? <button className="link idx" onClick={() => openPrices([g.index!.id])}>index <span className={idx.cls}>{idx.text}</span> on a year</button> : null}
                  </div>
                  {g.items.map((p) => (
                    <Fragment key={p.id}>
                      <PriceRow p={p} color={color} open={drill === p.id} onOpen={(id) => setDrill(drill === id ? null : id)} />
                      {drill === p.id && <PriceDrill id={p.id} color={color} openPrices={openPrices} />}
                    </Fragment>
                  ))}
                </div>
              );
            })}
          </div>
          <p className="caption">Change against the same month a year ago. World Bank Pink Sheet (nominal US$){d.board.some((g) => g.id === "nz") ? ", FAO food price index and ANZ commodity price index" : ""}.
            Click a price to fold open its local prices (where tagged) and what each seller gets per tonne.</p>
        </div>
      ) : (
        <div className="card"><p>No commodity prices stored yet. They come from the World Bank Pink Sheet during <code>.\refresh.bat</code>.</p></div>
      )}

      <Grid className="two">
        <div className="card">
          <div className="card-head"><h3>World goods trade by sector group</h3><CardAsk onAsk={askTrade} /></div>
          <div className="sx-bars">
            {d.trade_groups.map((g) => {
              const c = change(pctSince(g.value, g.then));
              return (
                <div className="sx-bar" key={g.id} style={{ ["--sg" as string]: groupVar(g.id) }}>
                  <a href="#" onClick={(e) => { e.preventDefault(); openGroup(g.id); }}>{g.name}</a>
                  <span className="track"><span style={{ width: `${(100 * g.value) / maxTrade}%` }} /></span>
                  <span className="v">{money(g.value).replace("US$ ", "$").replace(" trillion", " trn").replace(" billion", " bn")}</span>
                  <span className="note"><span className={c.cls}>{c.text}</span> since {g.since} · {g.top.map((t) => `${t.name} ${t.share}%`).join(", ")}</span>
                </div>
              );
            })}
          </div>
          <p className="caption">Exports in the latest BACI year, every stage of every sector in the group added up (ore and metal both count), so groups overlap
            less than they look. Top sellers are shares of the group.</p>
        </div>
        <div className="card">
          <div className="card-head"><h3>Where New Zealand counts</h3><CardAsk onAsk={askNz} /></div>
          {d.nz.length ? (
            <>
              {d.nz.map((z) => {
                const c = change(z.price_y1);
                return (
                  <div className="sx-nz" key={z.sector}>
                    <span><Link href={`/sectors/${z.sector}?country=NZL`}>{z.name}</Link> <span className="muted small">{z.stage}</span></span>
                    <span className="v">{z.share.toFixed(1)}%</span>
                    <span className="small muted" style={{ textAlign: "right" }}>{ord(z.rank)} of {z.of}</span>
                    <span className={`v ${c.cls}`} title="The sector's price over the past year">{c.text}</span>
                  </div>
                );
              })}
              <p className="caption">New Zealand&apos;s biggest shares of world exports, with the sector&apos;s price over the past year.</p>
            </>
          ) : <p className="muted">No trade by product stored yet (CEPII BACI).</p>}
        </div>
      </Grid>

      <p><button className="link" onClick={() => openGroup("")}>Every sector, with its trade, price and who makes the most ({list.sectors.length})</button></p>
    </>
  );
}
