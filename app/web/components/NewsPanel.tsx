"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import NewsStats, { KIND_LABEL } from "@/components/NewsStats";
import { api, type NewsArticle, type NewsPreview, type WatchHit } from "@/lib/api";
import { useEntityNames } from "@/lib/flags";
import { useRouter } from "next/navigation";
import { eventHref, looksLikeEvent, openFromNews } from "@/lib/bigevents";

// A news item on the map, opened large: the place, headline, picture, summary, related reports,
// when and where it came from, and the other news kept about the same country in the map's
// time window, stepped through with the arrows (or the arrow keys).
// Pictures and summaries come from the feeds; for the item on show, the article's own page is
// read once for the picture and summary it offers link previews (Settings > Briefing and the map: Read article pages).

const SOURCE_KIND: Record<string, string> = {
  feeds: "News feed", wikipedia: "Wikipedia Current events", reliefweb: "ReliefWeb (UN)", gdelt: "GDELT",
};

const previews = new Map<string, Promise<NewsPreview>>();
function previewOf(url: string): Promise<NewsPreview> {
  if (!previews.has(url)) {
    const p = api.newsPreview(url);
    p.catch(() => previews.delete(url));
    previews.set(url, p);
  }
  return previews.get(url)!;
}

const same = (a: NewsArticle, b: NewsArticle) => (!!a.url && a.url === b.url) || a.headline === b.headline;

const stamp = (a: NewsArticle) => {
  const t = a.time ? Date.parse(a.time) : NaN;
  return Number.isNaN(t) ? Date.parse(`${a.date}T12:00:00Z`) : t;
};
const DAY = 86_400_000;

// kind: how the app found it (source); type: kind of news (war and attacks, politics...) from the numbers card.
export type NewsFilter = { q: string; outlet: string; kind: string; within: string; sort: "found" | "new" | "old"; type?: string };
export const NO_FILTER: NewsFilter = { q: "", outlet: "", kind: "", within: "", sort: "found", type: "" };

// Which items of the list show beside the article, in what order (positions in the list).
export function filterArticles(list: NewsArticle[], f: NewsFilter, typeOf: Record<string, string> = {}): number[] {
  const words = f.q.toLowerCase().split(/\s+/).filter(Boolean);
  const latest = Math.max(...list.map(stamp).filter((t) => !Number.isNaN(t)));
  const out: number[] = [];
  list.forEach((x, i) => {
    if (f.outlet && (x.outlet ?? "") !== f.outlet) return;
    if (f.kind && (x.source ?? "") !== f.kind) return;
    if (f.type && typeOf[x.key] !== f.type) return;
    if (f.within && Number.isFinite(latest) && !(stamp(x) >= latest - Number(f.within) * DAY)) return;
    if (words.length) {
      const text = `${x.headline} ${x.detail ?? ""} ${x.outlet ?? ""}`.toLowerCase();
      if (!words.every((w) => text.includes(w))) return;
    }
    out.push(i);
  });
  if (f.sort !== "found") {
    const dir = f.sort === "new" ? -1 : 1;
    out.sort((a, b) => dir * ((stamp(list[a]) || 0) - (stamp(list[b]) || 0)));
  }
  return out;
}

// Choices for a drop-down: each value found in the list with its count, most common first.
function counted(vals: (string | null | undefined)[]): [string, number][] {
  const m = new Map<string, number>();
  for (const v of vals) if (v) m.set(v, (m.get(v) ?? 0) + 1);
  return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

// The article behind a map mark, then the other reports merged into it, then the rest of the country's news.
export function articlesFor(hit: WatchHit, more: NewsArticle[]): NewsArticle[] {
  const first: NewsArticle = {
    key: hit.key, source: hit.source ?? null, outlet: hit.outlet ?? hit.outlets[0] ?? null, date: hit.date, time: hit.time,
    headline: hit.headline, detail: hit.detail, url: hit.url, image: hit.image, tone: hit.tone, entities: hit.entities,
  };
  const out = [first];
  for (const a of [...(hit.articles ?? []), ...more]) if (!out.some((o) => same(o, a))) out.push(a);
  return out;
}

function when(a: NewsArticle): { day: string; utc: string | null; local: string | null } {
  const day = new Date(`${a.date}T12:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  if (!a.time) return { day, utc: null, local: null };
  const t = new Date(a.time);
  if (Number.isNaN(t.getTime())) return { day, utc: null, local: null };
  return {
    day: t.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }),
    utc: t.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZone: "UTC" }),
    local: t.toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" }),
  };
}

const host = (u: string | null | undefined) => {
  try { return u ? new URL(u).hostname.replace(/^www\./, "") : ""; } catch { return ""; }
};

// "The Guardian, world" -> "GW": a stand-in picture for reports that came without one.
const initials = (s: string) => s.split(/[\s,]+/).filter((w) => w && !/^(the|of|and)$/i.test(w)).map((w) => w[0]).join("").slice(0, 3).toUpperCase();

export default function NewsPanel({ hit, start, end, onClose }: {
  hit: WatchHit; start: string; end: string; onClose: () => void;
}) {
  const name = useEntityNames();
  const [more, setMore] = useState<NewsArticle[] | null>(null);
  const [moreError, setMoreError] = useState<string | null>(null);
  const [idx, setIdx] = useState(0);
  const [pv, setPv] = useState<Record<string, NewsPreview>>({});
  const [badImg, setBadImg] = useState<Record<string, true>>({});
  const [f, setF] = useState<NewsFilter>(NO_FILTER);
  const [typeOf, setTypeOf] = useState<Record<string, string>>({});

  useEffect(() => {
    let live = true;
    setIdx(0);
    setMore(null);
    setMoreError(null);
    api.newsAbout(hit.entity_id, start, end).then((r) => live && setMore(r.items))
      .catch((e) => live && (setMore([]), setMoreError(String(e.message || e))));
    return () => { live = false; };
  }, [hit.key, hit.entity_id, start, end]);

  const list = useMemo(() => articlesFor(hit, more ?? []), [hit, more]);
  const a = list[Math.min(idx, list.length - 1)];
  const p = a.url ? pv[a.url] : undefined;

  useEffect(() => {
    const url = a.url;
    if (!url || pv[url]) return;
    let live = true;
    previewOf(url).then((r) => live && setPv((m) => ({ ...m, [url]: r }))).catch(() => {});
    return () => { live = false; };
  }, [a.url]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = useMemo(() => filterArticles(list, f, typeOf), [list, f, typeOf]);
  const outlets = useMemo(() => counted(list.map((x) => x.outlet)), [list]);
  const kinds = useMemo(() => counted(list.map((x) => x.source)), [list]);
  const types = useMemo(() => counted(list.map((x) => typeOf[x.key])), [list, typeOf]);
  const filtered = f.q !== "" || f.outlet !== "" || f.kind !== "" || f.within !== "" || !!f.type;
  const pos = shown.indexOf(Math.min(idx, list.length - 1));
  // The arrows step through the list as filtered and sorted; from an article the filters hide, they go to the first or last shown.
  const go = (d: number) => {
    if (!shown.length) return;
    setIdx(pos < 0 ? shown[d > 0 ? 0 : shown.length - 1] : shown[(pos + d + shown.length) % shown.length]);
  };
  const setFilter = (part: Partial<NewsFilter>) => setF((o) => ({ ...o, ...part }));
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) return;
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight") go(1);
      else if (e.key === "ArrowLeft") go(-1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }); // eslint-disable-line react-hooks/exhaustive-deps

  const picOf = (x: NewsArticle) => {
    const u = x.image || (x.url ? pv[x.url]?.image : undefined);
    return u && !badImg[u] ? u : null;
  };
  const pic = picOf(a);
  const detail = a.detail ?? "";
  const summary = p?.description && p.description.length > detail.length + 20 && a.source !== "wikipedia" ? p.description : detail;
  const wikiContext = a.source === "wikipedia" && detail ? detail : null;
  const wikiSummary = a.source === "wikipedia" ? p?.description : null;
  const t = when(a);
  // Wikipedia's line points at a news site's article: name that site once its page has been read.
  const outlet = a.source === "wikipedia" ? p?.site ?? host(a.url) ?? a.outlet : a.outlet ?? p?.site ?? null;
  const kind = a.source ? SOURCE_KIND[a.source] ?? a.source : null;
  const isFirst = idx === 0;
  const related = isFirst
    ? list.slice(1).filter((x) => (hit.articles ?? []).some((h) => same(h, x)) && x.url)
    : [];
  const place = hit.place ? `${hit.place.lat.toFixed(1)}, ${hit.place.lon.toFixed(1)}` : null;
  const country = name(hit.entity_id);
  const others = (a.entities ?? []).filter((e) => e !== hit.entity_id).slice(0, 4);

  return (
    <div className="news-panel" role="dialog" aria-label={`News: ${a.headline}`}>
      <div className="news-main">
        <div className="news-top">
          <div className="news-chips">
            <Link className="news-chip" href={`/entity/${hit.entity_id}`} title="This country's page">{country}</Link>
            {others.map((e) => <Link key={e} className="news-chip" href={`/entity/${e}`}>{name(e)}</Link>)}
            {isFirst && (place
              ? <span className="news-chip place" title={`Placed at ${hit.place!.name}, a city the report names`}>{hit.place!.name} · {place}</span>
              : <span className="news-chip place" title="No city named, so the mark sits at the country's centre">Country centre</span>)}
            {isFirst && hit.words.map((w) => <span key={w} className="news-chip word" title="Your watch word (Settings > Briefing and the map)">“{w}”</span>)}
            {isFirst && <span className={`news-chip ${hit.confirmed ? "good" : ""}`}
              title={hit.confirmed ? "A dataset holds a matching event" : "Reported in the news, not yet confirmed by a dataset"}>
              {hit.confirmed ? `Confirmed: ${hit.confirmed_by ?? "a dataset has it"}` : "Not yet confirmed"}</span>}
          </div>
          <div className="news-nav">
            <span className="small muted" title={filtered ? `${list.length} in all before filtering` : undefined}>
              {pos < 0 ? "Hidden by filters" : `${pos + 1} of ${shown.length}${filtered ? " shown" : ""}`}{more === null ? "…" : ""}</span>
            <button onClick={() => go(-1)} disabled={shown.length < (pos < 0 ? 1 : 2)} aria-label="Previous article" title="Previous (←)">‹</button>
            <button onClick={() => go(1)} disabled={shown.length < (pos < 0 ? 1 : 2)} aria-label="Next article" title="Next (→)">›</button>
            <button className="close-x" onClick={onClose} aria-label="Close" title="Close (Esc)">×</button>
          </div>
        </div>
        <h2 className="news-headline">
          {a.url ? <a href={a.url} target="_blank" rel="noreferrer">{a.headline}</a> : a.headline}
        </h2>
        {wikiSummary && p?.title && <p className="small muted" style={{ marginTop: -6 }}>Source article: {p.title}</p>}
        <div className={`news-body ${pic ? "" : "no-pic"}`}>
          {pic && <a className="news-pic" href={a.url ?? pic} target="_blank" rel="noreferrer">
            <img src={pic} alt="" referrerPolicy="no-referrer" loading="lazy" onError={() => setBadImg((m) => ({ ...m, [pic]: true }))} />
          </a>}
          <div className="news-text">
            {wikiContext && <p className="small muted">Part of: {wikiContext}</p>}
            {summary && !wikiContext && <p>{summary}</p>}
            {wikiSummary && <p>{wikiSummary}</p>}
            {!summary && !wikiSummary && <p className="muted">{a.url && !p ? "Reading the article's summary…"
              : p?.off ? "No summary came with this item (reading article pages is off in Settings)."
              : p?.error ? `No summary came with this item, and the article page could not be read (${p.error}).`
              : "No summary came with this item."}</p>}
            {related.length > 0 && (
              <details className="news-related">
                <summary>Also reported by ({related.length})</summary>
                <ul>{related.map((x) => (
                  <li key={x.key}><a href={x.url!} target="_blank" rel="noreferrer">{x.outlet ?? host(x.url)}</a>: {x.headline}</li>
                ))}</ul>
              </details>
            )}
            <div className="news-meta">
              <span title="Day of the report">{t.day}</span>
              {t.utc && <span title={`Your time: ${t.local}`}>{t.utc} UTC · {t.local} your time</span>}
              {outlet && <span className="news-chip" title="Who reported it">{outlet}</span>}
              {kind && kind !== outlet && <span className="news-chip kind" title="How the app found it">{kind}</span>}
              {a.url && <span className="muted">{host(a.url)}</span>}
            </div>
            <div className="news-actions">
              {a.url && <a className="news-open" href={a.url} target="_blank" rel="noreferrer">Open article ↗</a>}
              <Link className="link small" href={`/entity/${hit.entity_id}`}>{country}: country page</Link>
              <Link className="link small" href={`/discover?tab=news&entity=${hit.entity_id}`}>All news</Link>
              {looksLikeEvent(a.headline) && <OpenAsEvent a={a} entity={hit.entity_id} />}
              <AskButton title={a.headline} entity={hit.entity_id} parts={() => [{
                key: "news", kind: "page", label: "News item",
                text: `${a.headline}\n${a.outlet ?? ""} ${a.date}${a.url ? ` ${a.url}` : ""}\n${summary || wikiSummary || ""}`,
              }]} />
            </div>
          </div>
        </div>
        <NewsStats entity={hit.entity_id} start={start} end={end} type={f.type ?? ""}
          setType={(k) => setFilter({ type: k })} onStats={(st) => setTypeOf(st.by_key)} />
      </div>
      <aside className="news-more">
        <h3>More about {country}</h3>
        <p className="small muted" style={{ margin: "0 0 6px" }}>{start} to {end}</p>
        {moreError && <p className="error small">{moreError}</p>}
        {list.length > 3 && (
          <div className="news-filters" role="search">
            <input type="search" value={f.q} placeholder="Filter by words…" aria-label="Filter by words"
              onChange={(e) => setFilter({ q: e.target.value })} />
            {outlets.length > 1 && (
              <select value={f.outlet} onChange={(e) => setFilter({ outlet: e.target.value })} aria-label="Outlet">
                <option value="">All outlets</option>
                {outlets.map(([o, n]) => <option key={o} value={o}>{o} ({n})</option>)}
              </select>
            )}
            {kinds.length > 1 && (
              <select value={f.kind} onChange={(e) => setFilter({ kind: e.target.value })} aria-label="Found by">
                <option value="">All ways found</option>
                {kinds.map(([k, n]) => <option key={k} value={k}>{SOURCE_KIND[k] ?? k} ({n})</option>)}
              </select>
            )}
            {types.length > 1 && (
              <select value={f.type ?? ""} onChange={(e) => setFilter({ type: e.target.value })} aria-label="Kind of news">
                <option value="">All kinds of news</option>
                {types.map(([k, n]) => <option key={k} value={k}>{KIND_LABEL[k] ?? k} ({n})</option>)}
              </select>
            )}
            <select value={f.within} onChange={(e) => setFilter({ within: e.target.value })} aria-label="How recent"
              title="Counted back from the newest item in the list">
              <option value="">Whole window</option>
              <option value="1">Newest day</option>
              <option value="3">Newest 3 days</option>
              <option value="7">Newest week</option>
              <option value="30">Newest month</option>
            </select>
            <select value={f.sort} onChange={(e) => setFilter({ sort: e.target.value as NewsFilter["sort"] })} aria-label="Order">
              <option value="found">This item first</option>
              <option value="new">Newest first</option>
              <option value="old">Oldest first</option>
            </select>
            {filtered && (
              <span className="news-filter-note small muted">
                {shown.length} of {list.length} shown
                <button onClick={() => setF((o) => ({ ...NO_FILTER, sort: o.sort }))}>Clear</button>
              </span>
            )}
          </div>
        )}
        <div className="news-more-list">
        {filtered && !shown.length && <p className="small muted">Nothing matches these filters.</p>}
        <ol>
          {shown.map((i) => {
            const x = list[i];
            const im = picOf(x);
            const w = when(x);
            return (
              <li key={x.key}>
                <button className={i === idx ? "on" : ""} onClick={() => setIdx(i)} aria-current={i === idx}>
                  {im ? <img src={im} alt="" referrerPolicy="no-referrer" loading="lazy" onError={() => setBadImg((m) => ({ ...m, [im]: true }))} />
                    : <span className="news-thumb">{initials(x.outlet ?? x.source ?? "?")}</span>}
                  <span className="news-more-text">
                    <span className="news-more-head">{x.headline}</span>
                    <span className="small muted">{w.day}{w.utc ? ` ${w.utc} UTC` : ""}{x.outlet ? ` · ${x.outlet}` : ""}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
        </div>
      </aside>
    </div>
  );
}

// "Open as event" for a news item that reads like a quake, flood, cyclone, fire or eruption: finds the official
// record within two days (or opens an event waiting for it) and goes to the event screen.
function OpenAsEvent({ a, entity }: { a: NewsArticle; entity: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const go = () => {
    setBusy(true);
    setErr(null);
    const ents = a.entities?.length ? a.entities : [entity];
    openFromNews(a.key, { headline: a.headline, detail: a.detail, date: a.date, entities: ents })
      .then((ev) => router.push(eventHref(ev.id)))
      .catch((e) => { setErr(String(e.message || e)); setBusy(false); });
  };
  return (
    <>
      <button className="small" onClick={go} disabled={busy} title="Find the official record and open the event screen">
        {busy ? "Opening…" : "Open as event"}
      </button>
      {err && <span className="error small">{err}</span>}
    </>
  );
}
