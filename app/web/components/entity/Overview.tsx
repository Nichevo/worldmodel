"use client";

// A country page's Overview, short enough for one screen: two rows of figures, then the map, the news, what is coming
// up, the trouble score, what changed and what the app expects, each a few lines with a link to the whole of it.
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { ShortLine, type Line } from "@/components/briefing/lines";
import { CW_LABEL } from "@/components/CrisisWatchCard";
import { openHistory } from "@/components/HistoryPopup";
import { api, type EconFigure, type EconNow, type EntityLatest, type Find, type NewsdeskStories, type ProfileRow, type TextField, type Voting } from "@/lib/api";
import { whenText } from "@/lib/bigevents";
import { monthName } from "@/lib/briefing";
import { calls, callWords, type Call } from "@/lib/calls";
import { dayText, valueText, localDay } from "@/lib/format";
import { geo } from "@/lib/geopol";
import { sparkPath } from "@/lib/look";
import { periodWords, px } from "@/lib/period";
import { useSettings } from "@/lib/settings";
import { partValue, stressApi, type StressOne } from "@/lib/stress";
import { news, type RecordRow } from "@/lib/whatsnew";
import CountryMap from "./CountryMap";

// undefined while it loads, null when it failed or there is none.
function useGot<T>(on: boolean, ask: () => Promise<T>, deps: unknown[]): T | null | undefined {
  const [got, setGot] = useState<T | null | undefined>(undefined);
  useEffect(() => {
    setGot(on ? undefined : null);
    if (!on) return;
    let live = true;
    ask().then((d) => live && setGot(d)).catch(() => live && setGot(null));
    return () => { live = false; };
  }, [on, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps
  return got;
}

const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
const nth = (n: number) => `${n.toLocaleString("en")}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
const isShare = (unit: string) => /percent|%|per 1,000|per woman|years/.test(unit) || unit === "";

// ---------------------------------------------------------------- the two rows of figures
type Tile = { key: string; name: string; value: string; meta: string; old?: boolean; path: string; indicator: string };
// Money now: the newest figure of each, monthly or quarterly where there is one, and what stands in where a country has none.
const MONEY: [string, string[]][] = [["Inflation", ["cpi", "hicp"]], ["Unemployment", ["unemp"]], ["Policy rate", ["rate", "interbank"]], ["GDP, on the quarter", ["gdp_q"]], ["GDP growth on a year ago", ["gdp_yq", "gdp_y"]],
  ["House prices", ["nz_median"]], ["House price index", ["hpi"]], ["Core inflation", ["core"]], ["10-year bond yield", ["bond"]], ["Pay on a year ago", ["wage_growth"]], ["Current account, share of GDP", ["ca"]], ["Government debt, share of GDP", ["debt"]], ["Foreign reserves", ["reserves"]]];
const PEOPLE = ["pop_total", "life_expectancy", "tfr", "median_age", "pop_share_65_plus", "net_migration"];
const SHORT: Record<string, string> = { gdp_per_capita_usd: "GDP per person", pop_total: "Population", life_expectancy: "Life expectancy", tfr: "Births per woman", median_age: "Median age", pop_share_65_plus: "Aged 65 and over",
  net_migration: "Net migration", pop_growth_rate: "Population growth", gdp_growth: "GDP growth", gdp_usd: "GDP", inflation: "Inflation" };
const YEAR = new Date().getFullYear();

function moneyTile(name: string, f: EconFigure): Tile {
  const dec = f.decimals ?? 1, value = (x: number) => valueText(x, f.unit, dec);
  const before = f.previous ? (value(f.previous.value) === value(f.latest.value) ? "no change" : `from ${value(f.previous.value)}`) : "";
  return { key: f.id, name, value: value(f.latest.value), indicator: f.indicator_id, old: f.stale || px(f.latest.period) < YEAR - 3,
    meta: [periodWords(f.latest.period), before].filter(Boolean).join(", "), path: sparkPath(f.spark.map(([p, v]) => [px(p), v]), 100, 30) };
}

// said: the year the row's own heading gives, so a figure repeats its year only where it is another one
function yearTile(p: ProfileRow, said = ""): Tile {
  const t = p.trend ?? [], prev = t.length > 1 ? t[t.length - 2][1] : null, d = prev === null ? 0 : p.value - prev;
  const text = isShare(p.unit) ? valueText(Math.abs(d), p.unit, p.decimals) : `${(Math.abs(d / (prev || 1)) * 100).toFixed(1)}%`;
  const none = prev === null ? "" : !/[1-9]/.test(text) ? "no change" : `${d > 0 ? "up" : "down"} ${text}`;
  return { key: p.indicator_id, name: SHORT[p.indicator_id] ?? p.name, value: `${valueText(p.value, p.unit, p.decimals)}${p.unit === "years" ? " years" : ""}`, indicator: p.indicator_id, old: Number(p.period) < YEAR - 3,
    meta: [p.period === said ? "" : p.period, p.period === said ? cap(none) : none, p.rank ? `${nth(p.rank)} of ${p.of}` : ""].filter(Boolean).join(", "), path: sparkPath(t, 100, 30) };
}

function Row({ name, note, tiles, open }: { name: string; note: string; tiles: Tile[]; open: (indicator: string) => void }) {
  if (!tiles.length) return null;
  return (
    <section aria-label={name} className="ov-row">
      <div className="ov-row-head"><h2>{name}</h2><span>{note}</span></div>
      <div className="ov-tiles">
        {tiles.map((t) => (
          <button key={t.key} className="ov-tile" onClick={() => open(t.indicator)} title={`${t.name}: open the chart`}>
            <span className="ov-tile-name">{t.name}</span>
            <span className="ov-tile-value"><b>{t.value}</b>{t.path && <svg viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden><path d={t.path} /></svg>}</span>
            <span className={`ov-tile-meta${t.old ? " old" : ""}`}>{t.meta}</span>
          </button>))}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- the cards beneath
function Block({ id, title, link, lines, wait, first = 6, quiet, children }: { id: string; title: string; link?: { href: string; label: string }; lines?: Line[]; wait?: boolean; first?: number; quiet?: boolean; children?: ReactNode }) {
  if (!wait && !children && !lines?.length) return null;
  return (
    <section className="card ov-card" id={`overview-${id}`} aria-label={title}>
      <div className="ov-head"><h2>{title}</h2>{link && <Link href={link.href}>{link.label}</Link>}</div>
      {children}
      {lines && lines.length > 0 && <ul className="ov-lines">{lines.slice(0, first).map((l) => <ShortLine key={l.key} l={l} quiet={quiet} />)}</ul>}
      {wait && !lines?.length && <p className="muted small">Loading…</p>}
    </section>
  );
}

function Trouble({ d, link }: { d: StressOne | null | undefined; link: string }) {
  if (d === null || (d && !d.row)) return null;
  const r = d?.row;
  const week = !r ? "" : Math.abs(r.week_change) < 0.05 ? "no change in a week" : `${r.week_change > 0 ? "up" : "down"} ${Math.abs(r.week_change).toFixed(1)} in a week`;
  const most = !r || !d ? [] : d.parts.map((p) => ({ p, c: r.parts[p.id] })).filter((x) => (x.c?.points ?? 0) >= 0.05).sort((a, b) => (b.c.points ?? 0) - (a.c.points ?? 0)).slice(0, 2);
  return (
    <Block id="stress" title="Trouble here" link={{ href: link, label: "Building up, ahead, past" }} wait={!d}>
      {r && d && <>
        <div className="ov-score"><b>{r.score.toFixed(1)} of 10</b><span>{nth(r.rank)} of {d.of}, {week}</span></div>
        <div className="ov-bars">
          {d.groups.map((g) => ({ g, v: r.groups[g.id] ?? 0 })).sort((a, b) => b.v - a.v).map(({ g, v }) => (
            <div key={g.id}><span>{g.name}</span><span className="ov-bar"><i style={{ width: `${Math.min(100, (v / Math.max(2, r.score)) * 100)}%` }} /></span><span>{v.toFixed(1)}</span></div>))}
        </div>
        {most.length > 0 && <div className="ov-note">Most of it: {most.map(({ p, c }) => `${p.name.toLowerCase()} (${partValue(p.id, c.value, c.shown)})`).join(", and ")}</div>}
      </>}
    </Block>
  );
}

function About({ entity, name, facts, link }: { entity: string; name: string; facts: TextField[]; link: string }) {
  const s = useSettings();
  const votes = useGot<Voting>(true, () => api.voting(entity, s.voting_compare), [entity, s.voting_compare]);
  const wars = useGot(true, () => geo.warsOf(entity), [entity]);
  const say = (key: string) => facts.find((f) => f.field_key === key)?.content.split("; ").map((x) => dayText(x)).join(", ");
  const last = (votes?.lines ?? []).filter((l) => l.id !== entity && l.points.length).map((l) => ({ name: l.name, at: l.points[l.points.length - 1] }));
  const year = last.length ? Math.max(...last.map((l) => l.at[0])) : 0;
  const rows: [string, ReactNode][] = ([["Head of state", say("P35")], ["Currency", say("P38")], ["Languages", say("P37")], ["Founded", say("P571")],
    ["Votes at the UN", last.length ? <>With {last.filter((l) => l.at[0] === year).map((l) => `${l.name} ${Math.round(l.at[1])}%`).join(", ")} ({year})</> : null],
    ["Part in wars now", wars?.wars.length ? <>{wars.wars.slice(0, 3).map((w, i) => <span key={w.id} title={w.role}>{i ? ", " : ""}<Link href={`/wars?c=${w.id}`}>{w.name}</Link></span>)}{wars.wars.length > 3 && <> and <Link href="/wars">{wars.wars.length - 3} more</Link></>}</> : null]] as [string, ReactNode][]).filter(([, v]) => v);
  if (!rows.length) return null;
  return (
    <Block id="about" title={`About ${name}`} link={{ href: link, label: "Read more" }}>
      <dl className="ov-about">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    </Block>
  );
}

export type OverviewProps = {
  entity: string; name: string; type: string; isGroup: boolean; profile: ProfileRow[]; facts: TextField[];
  show: (key: string) => boolean; // cards switched off in "Choose charts and cards"
  has: (key: string) => boolean; // cards this kind of place has
  open: (indicator: string) => void; // a figure's chart, in its own section
  at: (key: string) => string; // the address of a card of this page
};

export default function Overview({ entity, name, type, isGroup, profile, facts, show, has, open, at }: OverviewProps) {
  const s = useSettings();
  const desk = s.newsdesk_on !== false;
  const place = type !== "subnational";
  const econ = useGot<EconNow>(has("economy_now"), () => api.economyNow(entity), [entity]);
  const stress = useGot<StressOne>(has("stress") && show("stress"), () => stressApi.one(entity), [entity]);
  const stories = useGot<NewsdeskStories>(desk && place && show("latest"), () => api.newsdeskAbout(entity, 6), [entity]);
  const latest = useGot<EntityLatest>(!isGroup && show("latest"), () => api.entityLatest(entity), [entity]);
  const records = useGot<{ items: RecordRow[]; count: number }>(show("discover"), () => news.records({ entity, limit: 12 }), [entity]);
  const finds = useGot<{ items: Find[]; total: number }>(show("discover"), () => api.discoverEntity(entity, 12), [entity]);
  const said = useGot<{ calls: Call[] }>(place && show("coming"), () => calls.entity(entity), [entity]);

  // ---- figures: money from the newest months and quarters, or from the yearly ones where a place has no others
  const figures = (econ?.groups ?? []).flatMap((g) => g.figures);
  const perHead = profile.find((p) => p.indicator_id === "gdp_per_capita_usd");
  const used = new Set<string>();
  let money = MONEY.flatMap(([label, ids]) => {
    const f = ids.map((id) => figures.find((x) => x.id === id)).find((x) => x);
    if (!f || label.startsWith("GDP growth") && used.has("gdp_q") || label === "House price index" && used.has("nz_median")) return [];
    used.add(f.id);
    return [moneyTile(label, f)];
  }).slice(0, perHead ? 5 : 6);
  const fromYears = !money.length;
  if (fromYears) money = profile.filter((p) => /^(gdp_growth|gdp_usd|inflation)$/.test(p.indicator_id)).map((p) => yearTile(p));
  if (perHead) money.push(yearTile(perHead));
  const persons = [...PEOPLE, "pop_growth_rate"].flatMap((id) => profile.filter((p) => p.indicator_id === id)).slice(0, 6);
  const upTo = persons.map((p) => p.period).sort().pop() ?? "", people = persons.map((p) => yearTile(p, upTo));

  // ---- news: Newsdesk's stories about the country, then the feeds, events and CrisisWatch the app reads itself
  const cw = latest?.crisiswatch, told = new Set<string>();
  const newsLines: Line[] = [
    ...(cw && !["unchanged", "no_change"].includes(cw.subkind) ? [{ key: "cw", title: `CrisisWatch: ${cw.label.toLowerCase()}`, href: at("crisiswatch"), tag: cw.subkind === "deteriorated" || cw.subkind === "risk_alert" ? "Alert" : undefined,
      meta: [monthName(cw.month), cw.previous && cw.previous !== cw.subkind ? `last month ${(CW_LABEL[cw.previous] ?? cw.previous).toLowerCase()}` : "", cw.place].filter(Boolean).join(", ") }] : []),
    ...(stories?.stories ?? []).map((t) => ({ key: `n${t.id}`, title: t.title, url: t.link, tag: t.market_moving ? "Markets" : undefined, meta: [`${t.outlets ?? 0} outlets`, whenText(t.last_seen).ago].filter(Boolean).join(", ") })),
    ...(latest?.cards ?? []).filter((c) => c.kind !== "find").map((c) => ({ key: c.key, title: c.title, href: c.href, url: c.url, meta: [c.source, c.date ? dayText(c.date, { year: "auto" }) : ""].filter(Boolean).join(", ") })),
  ].filter((l) => { const k = l.title.toLowerCase(); if (told.has(k)) return false; told.add(k); return true; });

  // ---- coming up: the next figures and decisions, with what they are now
  const today = localDay(), dates = new Set<string>();
  const coming: Line[] = figures.filter((f) => f.next && f.next.date >= today).sort((a, b) => a.next!.date.localeCompare(b.next!.date) || Number(b.key) - Number(a.key))
    .filter((f) => { const k = `${f.next!.date}${f.next!.title}`; if (dates.has(k)) return false; dates.add(k); return true; })
    .map((f) => ({ key: f.id, lead: dayText(f.next!.date, { year: false }), title: [f.next!.title.replace(/ \((Stats NZ|ABS|ONS|BLS|BEA)\)$/, ""), f.next!.period ? periodWords(f.next!.period) : ""].filter(Boolean).join(", "), url: f.next!.url,
      right: `now ${valueText(f.latest.value, f.unit, f.decimals ?? 1)}`, tag: f.next!.estimated ? "About" : undefined }));

  // ---- what changed: the newest monthly figures, then records, then the best finds
  const isTile = new Set(money.map((t) => t.indicator));
  const moved = figures.filter((f) => !isTile.has(f.indicator_id) && f.freq !== "A" && !f.stale && f.previous && f.change && px(f.latest.period) > YEAR - 0.5 + (new Date().getMonth() - 6) / 12)
    .sort((a, b) => px(b.latest.period) - px(a.latest.period) || Number(b.key) - Number(a.key)).slice(0, 2);
  const popup = (indicator: string, label: string, unit: string, decimals: number | null) => () => openHistory({ indicator, entity, name, label, unit, decimals: decimals ?? 1 });
  const withUnit = (v: string, unit: string) => (/^%|percent|US\$|dollars|^(persons|people|number|count)$/i.test(unit) || unit.length > 6 ? v : `${v} ${unit}`);
  const changed: Line[] = [
    ...moved.map((f) => ({ key: f.id, title: f.label, meta: `${periodWords(f.latest.period)}, from ${valueText(f.previous!.value, f.unit, f.decimals ?? 1)}`, right: valueText(f.latest.value, f.unit, f.decimals ?? 1), open: popup(f.indicator_id, f.label, f.unit, f.decimals) })),
    ...(records?.items ?? []).map((r) => ({ key: `${r.indicator_id}:${r.kind}`, title: r.indicator_name, meta: `${r.kind_name}, ${periodWords(r.period)}`, right: withUnit(valueText(r.value, r.unit, r.decimals), r.unit), open: popup(r.indicator_id, r.indicator_name, r.unit, r.decimals) })),
    ...(records && !records.items.length ? finds?.items ?? [] : []).map((f) => ({ key: f.key, title: cap(f.headline.replace(`${name}: `, "")), meta: f.detail, href: `/discover?entity=${entity}` })),
  ];
  const bare = (q: string) => q.replace(`, ${name}`, "").replace(` in ${name}`, "");
  const expects: Line[] = (said?.calls ?? []).map((c) => ({ key: c.id, title: bare(c.question), href: c.href || "/predictions?tab=coming", right: callWords(c) }));

  return (
    <>
      <Row name={fromYears ? "Money" : "Money now"} note={fromYears ? "Yearly" : "The latest month, quarter or year"} tiles={money} open={open} />
      <Row name="People" note={upTo && `Yearly, ${upTo}`} tiles={people} open={open} />
      <div className="ov-columns">
        <div>
          {!isGroup && place && show("country_map") && <CountryMap entity={entity} name={name} />}
          {!isGroup && show("about") && <About entity={entity} name={name} facts={facts} link={at("about")} />}
        </div>
        <div>
          <Block id="latest" title={`Latest on ${name}`} link={{ href: at(desk && stories?.stories.length ? "newsdesk" : "latest"), label: "All news" }} lines={newsLines} wait={stories === undefined || latest === undefined} />
          {show("coming") && <Block id="coming" title="Coming up" link={{ href: "/outlook?tab=calendar", label: "Every date" }} lines={coming} first={5} quiet />}
        </div>
        <div>
          <Trouble d={stress} link={at("stress")} />
          <Block id="changed" title="What changed" link={{ href: `/discover?entity=${entity}`, label: finds?.total ? `All ${finds.total} finds` : "All finds" }} lines={changed} first={4} wait={records === undefined} />
          {show("coming") && <Block id="expects" title="What the app expects" link={{ href: at("coming"), label: "Every forecast" }} lines={expects} first={4} />}
        </div>
      </div>
    </>
  );
}
