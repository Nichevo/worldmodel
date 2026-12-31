"use client";

// Everything the Briefing shows, in blocks under four lanes. Each block asks for its own figures, so a slow one never
// holds up the others. A block switched off in Settings (Newsdesk, Wikipedia page views, predictions...) is not there.
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { openHistory } from "@/components/HistoryPopup";
import { fmt } from "@/components/outlook/TroubleStory";
import { api, get, type BriefCard, type Briefing } from "@/lib/api";
import { eventHref, newCount, rangeText, whenText } from "@/lib/bigevents";
import { monthName } from "@/lib/briefing";
import { actualWords, calls, callWords, dueWords, movedWords, usualWords } from "@/lib/calls";
import { countText, dayText, localDay } from "@/lib/format";
import { useEntityNames } from "@/lib/flags";
import { outlookApi } from "@/lib/outlook";
import { useSettings } from "@/lib/settings";
import { CONF_LABEL, maxarList, notNow, setWatchMark, worthALook, type MarkKind, type WorthFind } from "@/lib/watches";
import { allNotes, boardsApi, fig, news, type FigureOut, type WhatsNew } from "@/lib/whatsnew";
import type { Line } from "./lines";
import { notifyNew } from "./notify";

export type LaneId = "happening" | "found" | "coming" | "yours";
export const LANES: [LaneId, string][] = [["happening", "Happening"], ["found", "Found"], ["coming", "Coming up"], ["yours", "Yours"]];

export type Block = {
  id: string; lane: LaneId; title: string;
  about: string; // what the full list shows, and where it comes from
  n: number | string; // how many in the full list
  lines: Line[] | null; // null: still loading
  front?: Line[]; // the front page's own short form
  first: number; // lines on the front page; 0: only its name, in the rows at the foot of the lane
  fixed?: boolean; // the same number of lines whatever the setting
  quiet?: boolean; // the figure on the right is an aside
  bar?: { right: number; wrong: number; waiting: number };
  more?: { href: string; label: string }; // a page with all of it
  change?: { href: string; label: string }; // in place of "All 5"
  error?: string;
};

// Each block's own fetch: undefined while it loads, null when it is off or failed.
function useGot<T>(on: boolean, ask: () => Promise<T>, deps: unknown[]): { d: T | null | undefined; error?: string } {
  const [got, setGot] = useState<{ d: T | null | undefined; error?: string }>({ d: undefined });
  useEffect(() => {
    if (!on) { setGot({ d: null }); return; }
    let live = true;
    ask().then((d) => live && setGot({ d })).catch((e) => live && setGot({ d: null, error: String(e.message || e) }));
    return () => { live = false; };
  }, [on, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps
  return got;
}

const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
const some = (list: string[], n = 6) => (list.length > n ? `${list.slice(0, n).join(", ")} and ${list.length - n} more` : list.join(", ").replace(/, ([^,]*)$/, " and $1"));
const count = (n: number, what: string) => (n ? `${n} ${what}${n === 1 ? "" : "s"}` : "");
const fromCard = (c: BriefCard, more: Partial<Line> = {}): Line => ({ key: c.key, title: c.title, entity: c.entities[0], entities: c.entities, href: c.href, url: c.url,
  detail: c.detail || undefined, source: c.source || undefined, meta: c.date ? dayText(c.date, { year: "auto" }) : undefined, tone: c.tone, chart: c.chart, ...more });

// 1,470 TWh: a short unit goes with the figure; % and US$ are in it already, and a long one is told in the full list.
const unitOf = (u: string) => (/^%|percent|US\$|dollars|^(persons|people|number|count)$/i.test(u ?? "") ? "" : u ?? "");
const withUnit = (v: string, u: string) => (unitOf(u) && unitOf(u).length <= 8 ? `${v} ${u}` : v);

const RATINGS: [string, string][] = [["risk_alert", "Risk alert"], ["deteriorated", "Worse"], ["resolution_opportunity", "Chance to end it"], ["improved", "Better"]];
const ALERT = { jump: "More news", worse: "Worse news", due: "Coming" } as const;
const TROUBLE: Record<string, string> = { downturn: "economy shrinks next year", recession: "recession in 12 months", crisis: "CrisisWatch worse next month",
  coup: "coup attempt in 12 months", fighting: "deaths in fighting next month", quake: "big quake nearby next month" };
type Move = { entity: string; name: string; family: string; from: number; to: number; why: string };

function figureLine(f: FigureOut): Line {
  const e = f.expected, words = `${f.period}, from ${fig(f.before, f.unit, f.decimals)}`;
  const range = e?.lo != null && e.hi != null && f.figure !== "rate" ? `, with an 80% range of ${fig(e.lo, f.unit, f.decimals)} to ${fig(e.hi, f.unit, f.decimals)}` : "";
  return { key: `${f.entity_id}:${f.figure}`, entity: f.entity_id, title: f.label, right: fig(f.value, f.unit, f.decimals), tag: f.surprise ? "Surprise" : undefined,
    meta: f.surprise && e ? `${f.period}. We expected ${fig(e.mean, f.unit, f.decimals)}` : words,
    detail: `${f.surprise ? `It was ${fig(f.before, f.unit, f.decimals)} before.` : ""}${e ? ` The app expected ${fig(e.mean, f.unit, f.decimals)}${range}.` : ""}${f.surprise ? ` It came in ${{ above: "above that range", below: "below that range", cut: "as a cut", raised: "as a rise" }[f.surprise]}.` : ""}`.trim() || undefined,
    open: () => openHistory({ indicator: f.indicator_id, entity: f.entity_id, name: f.name, label: f.label, unit: f.unit, decimals: f.decimals }) };
}

// Worth a look: mark a find right or wrong (its watch gets louder or quieter), or put it aside for a month.
function WorthActions({ f }: { f: WorthFind }) {
  const [done, setDone] = useState<string | null>(null);
  const mark = (v: "yes" | "no") => {
    setDone(v === "yes" ? "Marked right" : "Marked wrong");
    setWatchMark((f.mark_kind || f.watch) as MarkKind, f.mark_id || f.id, v, { confidence: f.confidence, lon: f.lon, lat: f.lat, label: f.title }).catch(() => undefined);
  };
  if (done) return <span className="muted">{done}</span>;
  return <>
    <Link href={f.open}>{f.open_label}</Link>
    <button className="link" onClick={() => mark("yes")} title="The watch gets louder if it is often right">Looks right</button>
    <button className="link" onClick={() => mark("no")} title="A watch often wrong lets through only its surest finds">Wrong</button>
    <button className="link" onClick={() => { setDone("Put aside for a month"); notNow(f.id, f.size).catch(() => undefined); }} title="Hide it for a month; it comes back only if it grows">Not now</button>
  </>;
}

export default function useBlocks(b: Briefing | null, briefError: string | null, days: number | undefined, ready: boolean): { blocks: Block[]; since: WhatsNew | null } {
  const s = useSettings();
  const name = useEntityNames();
  const desk = s.newsdesk_on !== false;
  const stories = useGot(desk, () => api.newsdeskTop(8), []);
  const events = useGot(s.bigevents_on !== false, () => newCount(), []);
  const maxar = useGot(s.maxar_on !== false, () => maxarList(), []);
  const wiki = useGot(s.attention_on !== false, () => outlookApi.attentionTop(), []);
  const since = useGot(ready, () => news.since(days), [days]);
  const worth = useGot((s.worth_a_look_count ?? 5) > 0, () => worthALook(true), []);
  const deskFinds = useGot(desk && s.newsdesk_highlights !== false, () => api.newsdeskHighlights(), []);
  const deskComing = useGot(desk && s.newsdesk_upcoming !== false, () => api.newsdeskComing(), []);
  const dates = useGot(true, () => outlookApi.calendar(undefined, 14), []);
  const said = useGot(s.calls_briefing !== false, () => calls.briefing(), []);
  const trouble = useGot(s.calls_briefing !== false, () => get<{ moves: Move[] }>("/outlook/trouble", { since: 7 }), []);
  const day = useGot(s.on_this_day !== false, () => news.onThisDay(), []);
  const mine = useGot(true, () => Promise.all([boardsApi.list(), allNotes()]), []);

  const told = useRef(false);
  useEffect(() => { if (events.d && s.bigevents_notify && !told.current) { told.current = true; notifyNew(events.d); } }, [events.d, s.bigevents_notify]);

  const out: Block[] = [];
  const put = (x: Omit<Block, "n"> & { n?: number | string }) => out.push({ ...x, n: x.n ?? x.lines?.length ?? "" });
  const lane = (g: (c: BriefCard) => boolean) => b?.lanes.happening.filter(g) ?? null;
  const waits = (x: { d: unknown }) => x.d === undefined;

  // ---- Happening. With no Newsdesk, or nothing in it yet, the top stories are the news feeds' own.
  const feed = lane((c) => c.group === "news")?.map((c) => fromCard(c, { meta: [c.source, c.date ? dayText(c.date, { year: "auto" }) : ""].filter(Boolean).join(", ") })) ?? null;
  const told8 = stories.d?.stories ?? [];
  if (waits(stories) || told8.length) put({ id: "stories", lane: "happening", title: "Top stories", first: 5, fixed: s.briefing_lines <= 5, quiet: true,
    about: `The stories most outlets carry, from Newsdesk${stories.d?.made_at ? `, ${whenText(stories.d.made_at).ago}` : ""}.`, more: stories.d?.home ? { href: `${stories.d.home}/stories`, label: "Open Newsdesk" } : undefined,
    lines: waits(stories) ? null : told8.map((t) => ({ key: String(t.id), title: t.title, url: t.link, entity: t.countries?.[0], entities: t.countries ?? [], right: count(t.outlets ?? 0, "outlet"), source: "Newsdesk",
      tag: t.market_moving ? "Markets" : undefined,
      detail: `Last seen ${whenText(t.last_seen).ago}, in ${count(t.languages ?? 0, "language")}${t.outlet_names?.length ? `: ${some(t.outlet_names)}` : ""}.${t.leaning?.lean && (t.leaning.lean.left || t.leaning.lean.centre || t.leaning.lean.right)
        ? ` Outlets by leaning: ${t.leaning.lean.left ?? 0} left, ${t.leaning.lean.centre ?? 0} centre, ${t.leaning.lean.right ?? 0} right.` : ""}` })) });
  else put({ id: "stories", lane: "happening", title: "Top stories", first: 5, fixed: s.briefing_lines <= 5, about: "The newest and most important headlines from the news feeds.", lines: b ? feed : null, more: { href: "/discover?tab=news", label: "All the news" } });
  const pics = (maxar.d?.rows ?? []).filter((m) => m.new);
  if (s.bigevents_on !== false) put({ id: "big", lane: "happening", title: "Big events", first: 3, quiet: true, error: events.error, more: { href: "/events?tab=big", label: "All big events" },
    about: "Large quakes, storms, floods and fires, each checked again on a timetable. The deadliest come first.",
    lines: waits(events) ? null : [
      ...[...(events.d?.events ?? [])].sort((x, y) => (y.deaths_likely?.max ?? 0) - (x.deaths_likely?.max ?? 0)).map((e) => ({ key: e.id, title: e.name, entity: e.country, href: eventHref(e.id), right: e.new ? `${e.new} new` : undefined,
        meta: [whenText(e.time).ago, e.deaths_likely ? `${rangeText(e.deaths_likely)} deaths likely` : ""].filter(Boolean).join(", "), detail: `${e.kind_name}${e.alert ? `, ${e.alert} alert` : ""}.` })),
      ...pics.map((m) => ({ key: `maxar:${m.id}`, title: `Sharp pictures: ${m.title}`, href: m.centre ? `/spotting?tab=thennow&lon=${m.centre[0]}&lat=${m.centre[1]}&z=14` : null, source: `${m.who ?? "Maxar"} open data`,
        meta: m.last ? `Pictures ${m.first && m.first !== m.last ? `${dayText(m.first)} to ` : "of "}${dayText(m.last)}` : undefined }))] });
  const cw = lane((c) => c.group === "crisiswatch");
  put({ id: "crisiswatch", lane: "happening", title: b?.crisiswatch_month ? `CrisisWatch, ${monthName(b.crisiswatch_month)}` : "CrisisWatch", first: 2, fixed: true, more: { href: "/crisiswatch", label: "The month on a map" },
    about: "Situations whose rating changed this month, from the International Crisis Group. Each country opens its own text.",
    front: RATINGS.flatMap(([id, label]) => {
      const who = (cw ?? []).filter((c) => c.rating === id);
      return who.length ? [{ key: id, title: `${label}: ${some(who.map((c) => b?.names[c.entities[0]] ?? c.title))}`, href: "/crisiswatch" }] : [];
    }),
    lines: cw?.map((c) => fromCard(c, { meta: RATINGS.find(([id]) => id === c.rating)?.[1], title: c.title.split(":")[0] })) ?? null });
  put({ id: "reported", lane: "happening", title: "Reported in the news", first: 0, more: { href: "/settings#watch-words", label: "Edit the watch words" },
    about: "News that names one of your watch words. Marked confirmed once a dataset has the event too.",
    lines: lane((c) => c.group === "watch")?.map((c) => fromCard(c, { tag: c.confirmed ? "Confirmed" : undefined, meta: [cap(c.word ?? ""), dayText(c.date, { year: "auto" })].filter(Boolean).join(", "), source: undefined })) ?? null });
  put({ id: "other", lane: "happening", title: "Other events", first: 0, more: { href: "/events", label: "All events" }, about: "Dated events from the app’s own sources.", lines: lane((c) => c.kind === "event")?.map((c) => fromCard(c)) ?? null });
  if (told8.length) put({ id: "headlines", lane: "happening", title: "Headlines", first: 0, more: { href: "/discover?tab=news", label: "All the news" }, about: "The newest and most important headlines from the news feeds.", lines: feed });
  put({ id: "advice", lane: "happening", title: "Travel advice changes", first: 0, about: "Changes to the levels New Zealand, Australia, the United Kingdom and the United States give.", lines: lane((c) => c.group === "advisory")?.map((c) => fromCard(c)) ?? null });
  if (s.attention_on !== false) put({ id: "wiki", lane: "happening", title: "Most read on Wikipedia", first: 0, error: wiki.error, more: { href: "/outlook?tab=attention", label: "Page views" },
    about: `Country articles among the 1,000 most read${wiki.d?.day ? ` on ${dayText(wiki.d.day)}` : " in a day"}, then your countries read more than usual this week.`,
    lines: waits(wiki) ? null : [...(wiki.d?.countries ?? []).slice(0, 12).map((c) => ({ key: c.entity, title: c.name, entity: c.entity, href: `/entity/${c.entity}#attention`, meta: `Number ${c.rank} that day`, right: countText(c.views) })),
      ...(wiki.d?.key ?? []).filter((k) => (k.ratio ?? 0) >= 1.5).map((k) => ({ key: `up:${k.entity}`, title: `${k.name}: read more than usual`, entity: k.entity, href: `/entity/${k.entity}#attention`, right: `${k.ratio!.toFixed(1)} times` }))] });

  // ---- Found
  const w = since.d ?? null;
  put({ id: "figures", lane: "found", title: "Figures out", first: 4, error: since.error, more: { href: "/economy", label: "Economy" },
    about: "Economic figures out for your key countries, against the app’s own forecast from the ones before. Surprises, outside its 80% range, come first.",
    lines: w ? [...w.figures].sort((x, y) => Number(!!y.surprise) - Number(!!x.surprise)).map(figureLine) : waits(since) ? null : [] });
  put({ id: "records", lane: "found", title: "Records", first: 3, error: since.error, more: { href: "/records", label: "The Records board" },
    about: "Figures at their highest or lowest ever, or in ten years.",
    lines: w ? w.records.map((r) => ({ key: `${r.indicator_id}:${r.entity_id}`, entity: r.entity_id, title: r.indicator_name, meta: `${r.kind_name}, ${r.period}`, right: withUnit(fig(r.value, r.unit, r.decimals), r.unit),
      detail: [unitOf(r.unit).length > 8 ? `In ${r.unit}.` : "", r.last_time ? `Last this ${r.kind.startsWith("high") ? "high" : "low"} in ${r.last_time.slice(0, 4)}.` : ""].filter(Boolean).join(" ") || undefined,
      open: () => openHistory({ indicator: r.indicator_id, entity: r.entity_id, name: r.name, label: r.indicator_name, unit: r.unit, decimals: r.decimals }) })) : waits(since) ? null : [] });
  if ((s.worth_a_look_count ?? 5) > 0 && !worth.d?.off) put({ id: "space", lane: "found", title: "Worth a look from space", first: 3, quiet: true, error: worth.error, more: { href: "/spotting", label: "The Satellite page" },
    about: `The best of ${worth.d?.new ?? 0} new satellite and ship finds this week, at most two from one watch. Possibilities to check, not findings.${worth.d?.notes?.length ? ` ${worth.d.notes.join(" ")}` : ""}`,
    lines: waits(worth) ? null : (worth.d?.items ?? []).map((f) => ({ key: f.id, title: f.title, href: f.open, meta: f.group, right: f.confidence ? CONF_LABEL[f.confidence] : undefined,
      detail: [`${cap(f.why)}.`, f.check_words].filter(Boolean).join(" "), actions: <WorthActions f={f} /> })) });
  put({ id: "finds", lane: "found", title: "Discover’s finds", first: 0, more: { href: "/discover", label: "All finds" }, about: "The strongest patterns in the last refresh.",
    lines: b?.lanes.found.map((c) => fromCard(c, { meta: c.source, source: undefined, tag: c.new ? "New" : undefined, entity: c.entities.length === 1 ? c.entities[0] : null })) ?? null });
  if (deskFinds.d?.items?.length) put({ id: "desk", lane: "found", title: "News desk’s finds", first: 0, more: deskFinds.d.home ? { href: `${deskFinds.d.home}/worth`, label: "Open Newsdesk" } : undefined,
    about: "What Newsdesk’s own checks found: early signs, blind spots and under-covered countries. Not confirmed.",
    lines: deskFinds.d.items.map((f, i) => ({ key: `${f.kind}:${i}`, title: f.what, meta: f.name, url: f.link, entity: f.countries.length === 1 ? f.countries[0] : null, entities: f.countries, source: "Newsdesk" })) });

  // ---- Coming up
  const today = localDay();
  const releases = (dates.d?.items ?? []).filter((r) => !r.past).map((r) => {
    const f = r.figure, u = f?.unit ?? "%", expect = f?.forecast?.value ?? r.expected?.value, before = f?.actual ?? f?.before;
    return { day: r.nz_date, l: { key: `rel:${r.country}:${r.title}:${r.date}`, entity: r.country, title: r.title, url: r.url || null, href: null, lead: dayText(r.nz_date, { year: false }),
      meta: [expect != null ? `We expect ${fig(expect, u, f?.decimals ?? 1)}` : "", before ? `${expect != null ? "after" : "Now"} ${fig(before.value, u, f?.decimals ?? 1)}` : ""].filter(Boolean).join(", ") || undefined,
      detail: `${r.nz_time}${r.period ? `, for ${r.period}` : ""}.${r.estimated ? " The date is an estimate." : ""}`, source: r.from } as Line };
  });
  const due = (b?.lanes.due ?? []).filter((c) => (c.date ?? "") >= today).map((c) => ({ day: c.date!, l: fromCard(c, { lead: dayText(c.date, { year: false }), meta: c.group === "prediction" ? "Your prediction" : c.group === "crowd" ? "Crowd question closes" : undefined }) }));
  const next = [...releases, ...due].sort((x, y) => x.day.localeCompare(y.day)).map((x) => x.l);
  put({ id: "dates", lane: "coming", title: "Dates", first: 3, error: dates.error, more: { href: "/outlook?tab=calendar", label: "Release calendar" },
    about: "Figures, decisions and elections with a known day, and your own predictions and followed crowd questions when they come due.", lines: waits(dates) && !b ? null : next });
  if (s.calls_briefing !== false && !said.d?.off) {
    put({ id: "expects", lane: "coming", title: "The app expects", first: 3, error: said.error, more: { href: "/predictions?tab=coming", label: "All coming up" }, about: "The app’s open forecasts that are furthest from the usual.",
      lines: waits(said) ? null : (said.d?.expects ?? []).map((c) => ({ key: c.id, title: c.question, entity: c.entity, href: c.href || "/predictions?tab=coming", right: callWords(c), meta: [cap(movedWords(c) ?? usualWords(c) ?? ""), dueWords(c.due)].filter(Boolean).join(". "),
        detail: [callWords(c, true) !== callWords(c) ? `Likely range ${callWords(c, true)}.` : "", ...c.why.map((x) => `${cap(x)}.`), `${c.grade.label}, from ${c.who}.`].filter(Boolean).join(" ") })) });
    const cd = said.d?.came_due;
    if (waits(said) || cd?.total) put({ id: "went", lane: "coming", title: "How this week’s calls went", first: 1, fixed: true, n: cd?.total, bar: cd ? { right: cd.right, wrong: cd.wrong, waiting: cd.waiting } : undefined,
      more: { href: "/predictions?tab=back", label: "Look back" }, about: cd ? `Predictions that came due in the last seven days: ${cd.right} right, ${cd.wrong} wrong and ${cd.waiting} waiting for their figures.` : "Predictions that came due in the last seven days.",
      front: cd ? [{ key: "sum", title: `${cd.right} right, ${cd.wrong} wrong, ${cd.waiting} waiting for figures`, href: "/predictions?tab=back" }] : undefined,
      lines: waits(said) ? null : (cd?.calls ?? []).map((c) => ({ key: c.id, title: c.question, entity: c.entity, href: "/predictions?tab=back", right: c.result ? (c.result === "right" ? "Right" : "Wrong") : "Waiting",
        meta: `Said ${callWords(c)}${c.result ? `, came ${actualWords(c)}` : `. ${dueWords(c.due)}`}`, detail: c.note ?? undefined })) });
  }
  put({ id: "crowd", lane: "coming", title: "The crowd changed its mind", first: 2, more: { href: "/crowd?tab=moves", label: "All moves" }, about: "Questions on your key countries, or that you follow, whose chance moved most. Ones that are now near certain are left out.",
    lines: lane((c) => c.group === "crowd" && (c.chance ?? 0.5) > 0.03 && (c.chance ?? 0.5) < 0.97)?.map((c) => { const pts = Math.round(100 * (c.change ?? 0));
      return fromCard(c, { right: c.chance != null ? `${Math.round(100 * c.chance)}%` : undefined, meta: `${pts >= 0 ? "Up" : "Down"} ${Math.abs(pts)} points in ${Math.min(b!.days, 30) === 7 ? "a week" : count(Math.min(b!.days, 30), "day")}`, detail: undefined }); }) ?? null });
  if (s.calls_briefing !== false) put({ id: "moves", lane: "coming", title: "Biggest forecast moves", first: 0, error: trouble.error, more: { href: "/outlook?tab=trouble", label: "Trouble ahead" }, about: "Trouble ahead forecasts and Stress now scores that moved most.",
    lines: waits(trouble) ? null : [...(trouble.d?.moves ?? []).map((m) => ({ key: `${m.entity}:${m.family}`, title: cap(TROUBLE[m.family] ?? m.family), entity: m.entity, href: `/entity/${m.entity}`, right: fmt(m.to, m.family), meta: `${m.name}, from ${fmt(m.from, m.family)}`, detail: m.why ? `${cap(m.why)}.` : undefined })),
      ...(w?.moves ?? []).map((m) => ({ key: `stress:${m.entity_id}`, title: "Stress now", entity: m.entity_id, href: `/stress?pick=${m.entity_id}`, right: m.now.toFixed(1), meta: `${m.name}, from ${m.before.toFixed(1)}` }))] });

  // ---- Yours
  const alerts = lane((c) => c.group === "alert" || c.group === "query");
  if (alerts?.length) put({ id: "alerts", lane: "yours", title: "Your alerts", first: 3, more: { href: "/predictions?tab=watchlist", label: "Edit the watchlist" }, about: "Lines crossed on your watchlist, saved queries whose rows changed, and figures you asked to hear about.",
    lines: alerts.map((c) => fromCard(c, { meta: [c.detail, c.date ? dayText(c.date, { year: "auto" }) : ""].filter(Boolean).join(", "), detail: undefined })) });
  const jumps = deskComing.d?.alerts ?? [];
  if (jumps.length) put({ id: "storylines", lane: "yours", title: "Storylines you watch", first: 3, quiet: true, more: deskComing.d?.home ? { href: deskComing.d.home, label: "Open Newsdesk" } : undefined, about: "Alerts from Newsdesk on the storylines you follow.",
    lines: jumps.map((a, i) => ({ key: `${a.kind}:${i}`, title: a.title, meta: a.what, url: a.link, right: ALERT[a.kind], detail: a.at ? `${cap(whenText(a.at).ago)}.` : undefined, source: "Newsdesk" })) });
  const keys = b?.key_countries ?? [];
  if (!b || keys.length) put({ id: "countries", lane: "yours", title: "Your countries", first: Math.max(5, keys.length), fixed: true, quiet: true, change: { href: "/settings#discover", label: "Change" }, more: { href: "/settings#discover", label: "Change them" }, about: "What is new for each of your key countries.",
    lines: !b ? null : keys.map((id) => {
      const f = w?.figures.filter((x) => x.entity_id === id) ?? [], r = w?.records.filter((x) => x.entity_id === id) ?? [];
      return { key: id, title: b.names[id] ?? name(id), entity: id, href: `/entity/${id}`, right: [count(f.length, "figure"), count(r.length, "record")].filter(Boolean).join(", ") || undefined,
        detail: [f.length ? `Figures out: ${some(f.map((x) => `${x.label} ${fig(x.value, x.unit, x.decimals)}`))}.` : "", r.length ? `Records: ${some(r.map((x) => x.indicator_name))}.` : ""].filter(Boolean).join(" ") || undefined };
    }) });
  if (s.on_this_day !== false) put({ id: "day", lane: "yours", title: "On this day", first: 2, error: day.error, about: `${dayText(new Date(), { year: false })} in the app’s records of past years.`,
    lines: waits(day) ? null : (day.d?.items ?? []).map((e, i) => ({ key: `${e.year}:${i}`, title: e.title, entity: e.entity_id, lead: String(e.year), href: e.entity_id ? `/events?entity=${e.entity_id}&year=${e.year}` : null })) });
  put({ id: "kept", lane: "yours", title: "Kept lately", first: 0, more: { href: "/highlights", label: "All highlights" }, about: "Your newest highlights.", lines: b?.lanes.yours.map((c) => fromCard(c, { source: undefined })) ?? null });
  put({ id: "boards", lane: "yours", title: "Boards and notes", first: 0, more: { href: "/boards", label: "All boards" }, about: "Your boards, and your newest notes.",
    lines: waits(mine) ? null : [...(mine.d?.[0].boards ?? []).map((x) => ({ key: `b:${x.id}`, title: x.name, href: `/boards?b=${x.id}`, meta: count(x.cards.length, "card") || "Empty" })),
      ...[...(mine.d?.[1] ?? [])].sort((x, y) => y.created_at.localeCompare(x.created_at)).slice(0, 10).map((x) => ({ key: `n:${x.id}`, title: x.text, href: "/notes", entity: x.entity ?? null, meta: dayText(x.created_at, { year: "auto" }) }))] });
  if (briefError && !b) for (const x of out) if (x.lines === null) { x.lines = []; x.error = briefError; }
  return { blocks: out, since: w };
}
