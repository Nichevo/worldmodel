"use client";

// A Newsdesk story on the main map, opened large: where it is drawn and why, the headline (to the story's page in
// Newsdesk), what happened (the events Newsdesk's local model pulled out, with place and day), how many outlets and
// languages carry it, how its outlets lean, and the other Newsdesk stories about the same country, stepped through
// with the arrows (or the arrow keys). Uses the same frame as the map's news panel (NewsPanel).

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import type { NewsdeskMap, NewsdeskMapStory } from "@/lib/api";
import { whenText } from "@/lib/bigevents";
import { useEntityNames } from "@/lib/flags";
import { ND_THEMES, storyTheme, themeColor, themeLabel } from "@/lib/newsdeskMap";

const SIDES: [string, string, string][] = [["left", "Left", "--series-1"], ["centre", "Centre", "--muted"], ["right", "Right", "--div-neg-3"]];

function LeanBar({ counts }: { counts: Record<string, number> | undefined }) {
  const n = (k: string) => counts?.[k] ?? 0;
  const total = SIDES.reduce((a, [k]) => a + n(k), 0);
  if (!total) return null;
  return (
    <div className="small" title="Outlets carrying the story by their left-right leaning (Newsdesk's 90-day average for each outlet)">
      <div style={{ display: "flex", height: 8, borderRadius: 4, overflow: "hidden", margin: "4px 0", maxWidth: 260 }}>
        {SIDES.map(([k, , c]) => n(k) ? <span key={k} style={{ width: `${(n(k) / total) * 100}%`, background: `var(${c})` }} /> : null)}
      </div>
      <span className="muted">{SIDES.filter(([k]) => n(k)).map(([k, label]) => `${label} ${n(k)}`).join(" · ")}</span>
    </div>
  );
}

const day = (d: string | null) => d ? new Date(`${d.slice(0, 10)}T12:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" }) : null;

// group: a news group or country badge clicked on the map: the list is its stories (most important first) in place
// of the country's. period: how far back the map's news reaches ("last 24 hours").
export default function NewsdeskPanel({ data, id, group = null, period = "last three days", onClose }: {
  data: NewsdeskMap; id: number; group?: { ids: number[]; title: string } | null; period?: string; onClose: () => void;
}) {
  const name = useEntityNames();
  const byId = useMemo(() => new Map(data.stories.map((s) => [s.id, s])), [data]);
  const first = byId.get(id) ?? null;
  const country = first?.at?.country ?? first?.countries?.[0] ?? null;
  // The story clicked, then Newsdesk's other stories about the same country, most important first.
  const list = useMemo(() => {
    if (!first) return [] as NewsdeskMapStory[];
    if (group) {
      const got = group.ids.map((i) => byId.get(i)).filter((x): x is NewsdeskMapStory => !!x).sort((a, b) => (b.score ?? 0) - (a.score ?? 0));
      return got.length ? got : [first];
    }
    const out = [first];
    const ids = country ? data.countries[country] ?? [] : [];
    for (const x of ids) { const s = byId.get(+x); if (s && !out.includes(s)) out.push(s); }
    for (const s of data.stories) if (s !== first && !out.includes(s) && country && s.countries?.includes(country)) out.push(s);
    return out;
  }, [first, country, data, byId, group]);
  const [idx, setIdx] = useState(0);
  useEffect(() => setIdx(0), [id, group]);
  // Filters for the list beside the story: words, theme, and order (as listed, newest, most outlets).
  const [q, setQ] = useState("");
  const [themeF, setThemeF] = useState("");
  const [sort, setSort] = useState<"listed" | "new" | "outlets">("listed");
  const themes = useMemo(() => {
    const n = new Map<string, number>();
    for (const x of list) { const t = storyTheme(x) ?? "other"; n.set(t, (n.get(t) ?? 0) + 1); }
    return ND_THEMES.filter((t) => n.has(t.id)).map((t) => [t.id, n.get(t.id)!] as [string, number]);
  }, [list]);
  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const out = list.map((_, i) => i).filter((i) => {
      const x = list[i];
      if (themeF && (storyTheme(x) ?? "other") !== themeF) return false;
      const text = `${x.title} ${(x.events ?? []).map((e) => `${e.what} ${e.place ?? ""}`).join(" ")}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
    if (sort === "new") out.sort((a, b) => (list[b].last_seen ?? "").localeCompare(list[a].last_seen ?? ""));
    if (sort === "outlets") out.sort((a, b) => (list[b].outlets ?? 0) - (list[a].outlets ?? 0));
    return out;
  }, [list, q, themeF, sort]);
  const filtered = q !== "" || themeF !== "";
  const pos = shown.indexOf(Math.min(idx, list.length - 1));
  const go = (d: number) => {
    if (!shown.length) return;
    setIdx(pos < 0 ? shown[d > 0 ? 0 : shown.length - 1] : shown[(pos + d + shown.length) % shown.length]);
  };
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
  if (!first) return null;
  const st = list[Math.min(idx, list.length - 1)];
  const theme = storyTheme(st) ?? "other";
  const where = st.at;
  const last = whenText(st.last_seen);
  const started = whenText(st.started_at ?? st.first_seen);
  const others = (st.countries ?? []).filter((c) => c !== country).slice(0, 5);
  const cname = country ? name(country) : "this country";
  const home = data.home;

  return (
    <div className="news-panel" role="dialog" aria-label={`Newsdesk story: ${st.title}`}>
      <div className="news-main">
        <div className="news-top">
          <div className="news-chips">
            {country && <Link className="news-chip" href={`/entity/${country}`} title="This country's page">{cname}</Link>}
            {others.map((c) => <Link key={c} className="news-chip" href={`/entity/${c}`}>{name(c)}</Link>)}
            {where && (where.how === "country"
              ? <span className="news-chip place" title="Its events name no town the app knows, so the mark sits at the country's middle">Country's middle</span>
              : <span className="news-chip place" title={where.how === "town" ? `A place its events name${where.said ? `: "${where.said}"` : ""}` : "A big city named in what happened or the headline"}>
                  {where.name} · {where.lat?.toFixed(1)}, {where.lon?.toFixed(1)}</span>)}
            {(st.themes ?? []).map((t) => <span key={t} className="news-chip" style={{ borderColor: themeColor(t) }} title="Newsdesk theme">
              <i style={{ background: themeColor(t), display: "inline-block", width: 8, height: 8, borderRadius: 4, marginRight: 4 }} />{themeLabel(t)}</span>)}
            {st.market_moving && <span className="news-chip" title="Newsdesk found market words or listed companies in this story">markets</span>}
          </div>
          <div className="news-nav">
            <span className="small muted">{pos < 0 ? "Hidden by filters" : `${pos + 1} of ${shown.length}${filtered ? " shown" : ""}`}</span>
            <button onClick={() => go(-1)} disabled={shown.length < (pos < 0 ? 1 : 2)} aria-label="Previous story" title="Previous (←)">‹</button>
            <button onClick={() => go(1)} disabled={shown.length < (pos < 0 ? 1 : 2)} aria-label="Next story" title="Next (→)">›</button>
            <button className="close-x" onClick={onClose} aria-label="Close" title="Close (Esc)">×</button>
          </div>
        </div>
        <h2 className="news-headline" style={{ borderLeft: `4px solid ${themeColor(theme)}`, paddingLeft: 8 }}>
          {st.link ? <a href={st.link} target="_blank" rel="noreferrer">{st.title}</a> : st.title}
        </h2>
        <div className="news-body no-pic">
          <div className="news-text">
            {st.events?.length ? (
              <>
                <div className="lp-label">What happened</div>
                <ul style={{ margin: "2px 0 8px", paddingLeft: 18 }}>
                  {st.events.map((e, i) => (
                    <li key={i}>{e.what}
                      <span className="small muted">{[e.place, day(e.day), e.kind, e.reports ? `${e.reports} reports` : null].filter(Boolean).map((x) => ` · ${x}`).join("")}</span>
                    </li>))}
                </ul>
              </>
            ) : <p className="small muted">Newsdesk has not pulled out what happened yet (its events step reads stories carried by three or more outlets, when the PC is idle).</p>}
            <p style={{ margin: "4px 0" }}>
              <b>{st.outlets ?? 0}</b> outlets · <b>{st.languages ?? 0}</b> language{st.languages === 1 ? "" : "s"} · {st.articles ?? 0} articles
              {st.score != null && <> · score <b>{Math.round(st.score)}</b> of 100</>}
            </p>
            <LeanBar counts={st.leaning?.lean} />
            {st.outlet_names?.length ? <p className="small muted" style={{ margin: "6px 0" }}>Carried by {st.outlet_names.join(", ")}{(st.outlets ?? 0) > st.outlet_names.length ? " and more" : ""}</p> : null}
            <div className="news-meta">
              {started.ago && <span title={st.started_at ?? st.first_seen ?? ""}>Began {started.ago}</span>}
              {last.ago && <span title={st.last_seen ?? ""}>last reported {last.ago}</span>}
              <span className="news-chip kind" title="Grouped from many outlets and languages by Newsdesk, the separate news app">Newsdesk</span>
            </div>
            <div className="news-actions">
              {st.link && <a className="news-open" href={st.link} target="_blank" rel="noreferrer">Open in Newsdesk ↗</a>}
              {home && country && <a className="link small" href={`${home}/stories?country=${encodeURIComponent(country)}`} target="_blank" rel="noreferrer">All {cname} stories</a>}
              {country && <Link className="link small" href={`/entity/${country}`}>{cname}: country page</Link>}
              <AskButton title={st.title} entity={country ?? undefined} parts={() => [{
                key: "newsdesk", kind: "page", label: "News story grouped by Newsdesk",
                text: `${st.title}\n${st.outlets ?? 0} outlets, ${st.languages ?? 0} languages, score ${st.score ?? "?"}; countries ${(st.countries ?? []).join(", ")}\n`
                  + (st.events ?? []).map((e) => `- ${e.what}${e.place ? ` (${e.place})` : ""}${e.day ? ` ${e.day}` : ""}`).join("\n"),
              }]} />
            </div>
          </div>
        </div>
      </div>
      <aside className="news-more">
        <h3>{group ? group.title : `More about ${cname}`}</h3>
        <p className="small muted" style={{ margin: "0 0 6px" }}>Newsdesk, {period}{group ? ` · ${list.length} ${list.length === 1 ? "story" : "stories"}` : ""}</p>
        {list.length > 3 && (
          <div className="news-filters" role="search">
            <input type="search" value={q} placeholder="Filter by words…" aria-label="Filter by words" onChange={(e) => setQ(e.target.value)} />
            {themes.length > 1 && (
              <select value={themeF} onChange={(e) => setThemeF(e.target.value)} aria-label="Theme">
                <option value="">All themes</option>
                {themes.map(([t, n]) => <option key={t} value={t}>{themeLabel(t)} ({n})</option>)}
              </select>
            )}
            <select value={sort} onChange={(e) => setSort(e.target.value as typeof sort)} aria-label="Order">
              <option value="listed">This story first</option>
              <option value="new">Newest first</option>
              <option value="outlets">Most outlets first</option>
            </select>
            {filtered && (
              <span className="news-filter-note small muted">
                {shown.length} of {list.length} shown
                <button onClick={() => { setQ(""); setThemeF(""); }}>Clear</button>
              </span>
            )}
          </div>
        )}
        <div className="news-more-list">
        {filtered && !shown.length && <p className="small muted">Nothing matches these filters.</p>}
        <ol>
          {shown.map((i) => {
            const x = list[i];
            const t = storyTheme(x) ?? "other";
            const w = whenText(x.last_seen);
            return (
              <li key={x.id}>
                <button className={i === idx ? "on" : ""} onClick={() => setIdx(i)} aria-current={i === idx}>
                  <span className="news-thumb" style={{ background: themeColor(t), color: "#fff" }} title={themeLabel(t)}>{Math.round(x.score ?? 0)}</span>
                  <span className="news-more-text">
                    <span className="news-more-head">{x.title}</span>
                    <span className="small muted">{x.outlets ?? 0} outlets{w.ago ? ` · ${w.ago}` : ""}</span>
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
