"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import Grid from "@/components/Grid";
import { type CxArea, type CxAreas, type CxItem, type CxSearch, type CxThing, KIND_COLOUR, cxApi } from "@/lib/connections";

// Connections (Explore > Connections): how the app's figures, pages and models hang together.
//   The whole web   every data area, joined where the relationship scan found figures moving together
//   One thing       a figure, sector, page, model... in the middle with everything it touches: where it
//                   comes from, what moves with it, its forecast models, news that names it, and where
//                   the app shows it. Every row re-centres the web on itself.
//   Search          one word, every kind of thing that matches, grouped
// Nothing here says one thing causes another: links are things the data or the catalogues record.
type Tab = "web" | "thing" | "search";
const TOPS: [number, string][] = [[40, "Strongest 40"], [80, "80"], [0, "All"]];
const fmt = (n: number) => n.toLocaleString("en-NZ");
const firstWord = (name: string) => { const w = name.split(/[ ,(]/)[0]; return w === w.toUpperCase() ? w : w.toLowerCase(); };

function ConnectionsView() {
  const router = useRouter();
  const params = useSearchParams();
  const id = params.get("id");
  const q = params.get("q");
  const tab: Tab = id ? "thing" : q !== null || params.get("tab") === "search" ? "search" : "web";
  const go = useCallback((o: { id?: string | null; q?: string | null; tab?: Tab }) => {
    const s = new URLSearchParams();
    if (o.id) s.set("id", o.id);
    else if (o.q !== undefined && o.q !== null) s.set("q", o.q);
    else if (o.tab && o.tab !== "web") s.set("tab", o.tab);
    router.push(`/connections${s.toString() ? `?${s}` : ""}`, { scroll: !!o.id });
  }, [router]);
  const [allLinks, setAllLinks] = useState(false);
  const [web, setWeb] = useState<CxAreas | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { cxApi.areas(allLinks).then(setWeb).catch((e) => setErr(String(e.message ?? e))); }, [allLinks]);

  return (
    <Grid className="cx">
      <div>
        <h1 style={{ marginBottom: 4 }}>Connections</h1>
        <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>
          How everything joins up: which areas of data move together, where each figure comes from, the forecast models that read
          or forecast it, news that names it, and every page, story, sector and invention that uses it. Links come from the
          relationship scan and the app&apos;s own catalogues; none of them says one thing causes another.
        </p>
      </div>
      {web && <div className="cx-depth">{web.depth.map((d) => (
        <div key={d.what}><b>{fmt(d.n)}</b><span>{d.what}{d.more ? `, ${d.more}` : ""}</span></div>))}</div>}
      <div className="controls">
        <div className="seg" role="tablist">
          <button role="tab" aria-selected={tab === "web"} className={tab === "web" ? "on" : ""} onClick={() => go({ tab: "web" })}>The whole web</button>
          <button role="tab" aria-selected={tab === "thing"} className={tab === "thing" ? "on" : ""} onClick={() => go({ id: id ?? "indicator:tfr" })}>One thing</button>
          <button role="tab" aria-selected={tab === "search"} className={tab === "search" ? "on" : ""} onClick={() => go({ tab: "search" })}>Search</button>
        </div>
        <label className="small"><input type="checkbox" checked={allLinks} onChange={(e) => setAllLinks(e.target.checked)} /> Include links seen in fewer than {web?.min_countries ?? 30} countries</label>
      </div>
      {err && <p className="error">{err}</p>}
      {tab === "web" && web && <WebView web={web} open={(x) => go({ id: x })} />}
      {tab === "thing" && id && <ThingView id={id} allLinks={allLinks} open={(x) => go({ id: x })} />}
      {tab === "search" && <SearchView q={q ?? ""} setQ={(x) => router.replace(`/connections?q=${encodeURIComponent(x)}`)} open={(x) => go({ id: x })} />}
    </Grid>
  );
}

// ----------------------------------------------------------------------------- A: the whole web
function WebView({ web, open }: { web: CxAreas; open: (id: string) => void }) {
  const [top, setTop] = useState(40);
  const [sel, setSel] = useState("population");
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 700, h: 560 });
  useLayoutEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const links = top ? web.links.slice(0, top) : web.links;
  const shown = useMemo(() => {
    const ids = new Set(links.flatMap((l) => [l.a, l.b]));
    // areas in a ring, grouped loosely by subject so related ones sit near each other
    const ORDER = ["economy", "finance", "debt", "prices", "housing", "labour", "government", "living", "poverty", "inequality",
      "trade", "resources", "infrastructure", "transport", "energy", "environment", "pollution", "climate", "land", "agriculture",
      "nature", "hazards", "health", "population", "migration", "cities", "education", "development", "gender", "society",
      "values", "culture", "science", "technology", "internet", "politics", "democracy", "laws", "justice", "crime", "military", "conflict"];
    const rank = (a: string) => { const i = ORDER.indexOf(a); return i < 0 ? 99 : i; };
    return web.areas.filter((a) => ids.has(a.id)).sort((a, b) => rank(a.id) - rank(b.id));
  }, [web, links]);
  const area = web.areas.find((a) => a.id === sel) ?? shown[0];
  const narrow = size.w < 520;
  const cx = size.w / 2, cy = size.h / 2, R = Math.max(60, Math.min(size.w, size.h) / 2 - (narrow ? 70 : 100));
  const pos = new Map(shown.map((a, i) => {
    const t = -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(1, shown.length);
    return [a.id, { t, x: cx + R * Math.cos(t), y: cy + R * Math.sin(t), r: Math.max(4, Math.sqrt(a.figures) * (narrow ? 0.5 : 0.75)) }];
  }));
  const max = Math.max(1, ...links.map((l) => l.n));
  const mine = area ? web.links.filter((l) => l.a === area.id || l.b === area.id) : [];
  return (
    <div className="cx-webwrap">
      <div className="card">
        <div className="controls" style={{ marginBottom: 0 }}>
          <div className="seg sub">{TOPS.map(([n, label]) => (
            <button key={n} className={top === n ? "on" : ""} onClick={() => setTop(n)}>{label}</button>))}</div>
          <span className="small muted">{fmt(web.links.length)} links between areas; line weight is how many pairs of figures move together</span>
        </div>
        <div ref={box} className="cx-fig">
          <svg width={size.w} height={size.h} role="img" aria-label="Data areas joined by links found in the data">
            {links.map((l) => {
              const p = pos.get(l.a), o = pos.get(l.b);
              if (!p || !o) return null;
              const on = area && (l.a === area.id || l.b === area.id);
              return (
                <path key={`${l.a}-${l.b}`} d={`M${p.x},${p.y} Q${cx},${cy} ${o.x},${o.y}`} fill="none" stroke="var(--accent)" strokeLinecap="round"
                  strokeWidth={1 + (l.n / max) * (narrow ? 7 : 11)} opacity={on ? 0.85 : area ? 0.07 : 0.3}>
                  <title>{`${l.a} and ${l.b}: ${l.n} pairs`}</title>
                </path>
              );
            })}
            {shown.map((a) => {
              const p = pos.get(a.id)!;
              const c = Math.cos(p.t), s = Math.sin(p.t);
              const lx = cx + (R + p.r + 8) * c, ly = cy + (R + p.r + 8) * s;
              const anchor = Math.abs(c) < 0.1 ? "middle" : c > 0 ? "start" : "end";
              return (
                <g key={a.id} className="cx-node" tabIndex={0} role="button" aria-label={`${a.name}, ${a.figures} figures`}
                  onClick={() => setSel(a.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSel(a.id); } }}>
                  <circle cx={p.x} cy={p.y} r={p.r} fill={a.id === area?.id ? "var(--series-4)" : "var(--accent)"} stroke="var(--surface)" strokeWidth={2} />
                  <text x={lx} y={ly + (Math.abs(c) < 0.1 ? (s > 0 ? 12 : -4) : 4)} textAnchor={anchor}>{a.name}{narrow ? "" : ` ${fmt(a.figures)}`}</text>
                </g>
              );
            })}
          </svg>
        </div>
      </div>
      {area && <AreaCard area={area} links={mine} open={open} pick={setSel} />}
    </div>
  );
}

function AreaCard({ area, links, open, pick }: { area: CxArea; links: { a: string; b: string; n: number }[]; open: (id: string) => void; pick: (a: string) => void }) {
  const top = links[0]?.n ?? 1;
  return (
    <div className="card cx-side">
      <h2 style={{ margin: 0 }}>{area.name}</h2>
      <p className="small ink-2">{fmt(area.figures)} figures ({fmt(area.shown)} shown by default){area.examples.length ? `, such as ${area.examples.join(", ")}` : ""}.</p>
      {links.length ? <div className="cx-bars">{links.slice(0, 8).map((l) => {
        const o = l.a === area.id ? l.b : l.a;
        return <button key={o} className="cx-bar" onClick={() => pick(o)} title={`Show ${o}`}>
          <span>{o[0].toUpperCase() + o.slice(1)}</span><i style={{ width: `${(100 * l.n) / top}%` }} /><em>{l.n}</em></button>;
      })}</div> : <p className="small muted">No links to other areas among those shown.</p>}
      {area.models.length || area.projections ? <>
        <h3 className="cx-h">Forecasts on it</h3>
        <div>{area.models.map((m) => <Link key={m.name} className="chip cx-model" href={m.href}>{m.name}</Link>)}
          {area.projections ? <span className="chip cx-model">Published projections for {fmt(area.projections)} figures</span> : null}</div>
      </> : null}
      {area.pages.length ? <>
        <h3 className="cx-h">Where it lives in the app</h3>
        <div>{area.pages.map((p) => <Link key={p.href} className="chip" href={p.href}>{p.name}</Link>)}</div>
      </> : null}
      <p><button onClick={() => open(`area:${area.id}`)}>Everything {area.name.toLowerCase()} touches</button></p>
    </div>
  );
}

// ----------------------------------------------------------------------------- B: one thing in the middle
function Row({ it, open, right }: { it: CxItem; open: (id: string) => void; right?: React.ReactNode }) {
  return (
    <li>
      <button className="link" onClick={() => open(it.id)} title="Put it in the middle">{it.name}</button>
      <span className="muted">{right ?? it.detail}{" "}<Link href={it.href} className="cx-open" title={`Open ${it.name}`}>open</Link></span>
    </li>
  );
}

function Card({ title, note, kind, children }: { title: string; note?: string; kind: string; children: React.ReactNode }) {
  return (
    <div className="card cx-card" data-kind={kind} style={{ borderTopColor: KIND_COLOUR[kind] ?? "var(--border)" }}>
      <h3>{title}{note ? <small>{note}</small> : null}</h3>
      {children}
    </div>
  );
}

const LEFT = ["source", "area", "topic", "sector", "layer", "indicator"];
const RIGHT = ["page", "story", "episode", "invention", "future"];

function ThingView({ id, allLinks, open }: { id: string; allLinks: boolean; open: (id: string) => void }) {
  const [d, setD] = useState<CxThing | null>(null);
  const [err, setErr] = useState("");
  const [more, setMore] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => { setD(null); setErr(""); cxApi.thing(id, allLinks).then(setD).catch((e) => setErr(String(e.message ?? e))); }, [id, allLinks, tries]);
  const wrap = useRef<HTMLDivElement>(null);
  const [lines, setLines] = useState<{ d: string; c: string }[]>([]);
  useLayoutEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const draw = () => {
      const b = el.getBoundingClientRect(), mid = el.querySelector(".cx-centre")?.getBoundingClientRect();
      if (!mid || b.width < 760) { setLines([]); return; }
      setLines([...el.querySelectorAll<HTMLElement>(".cx-col .cx-card")].map((k) => {
        const r = k.getBoundingClientRect(), left = r.right <= mid.left;
        const x1 = (left ? r.right : r.left) - b.left, y1 = r.top + Math.min(r.height / 2, 40) - b.top;
        const x2 = (left ? mid.left : mid.right) - b.left, y2 = mid.top + mid.height / 2 - b.top, mx = (x1 + x2) / 2;
        return { d: `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`, c: KIND_COLOUR[k.dataset.kind ?? ""] ?? "var(--axis)" };
      }));
    };
    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(el);
    return () => ro.disconnect();
  }, [d, more]);
  if (err) return <p className="error">{err.includes("404") ? `Nothing called ${id} in the web.` : `Could not gather its connections (${err}).`} <button onClick={() => setTries(tries + 1)}>Try again</button></p>;
  if (!d) return <p className="muted">Gathering everything it touches…</p>;
  const g = (k: string) => d.groups.find((x) => x.kind === k);
  const list = (k: string) => {
    const x = g(k);
    return x ? <Card key={k} kind={k} title={x.label} note={x.total > x.items.length ? `${x.items.length} of ${fmt(x.total)}` : fmt(x.total)}>
      <ul className="cx-list">{x.items.slice(0, k === "indicator" && d.kind !== "indicator" ? 14 : 12).map((it) => <Row key={it.id} it={it} open={open} />)}</ul>
    </Card> : null;
  };
  const moves = more ? d.moves : d.moves.slice(0, 8);
  return (
    <Grid>
      <div ref={wrap} className="cx-ego">
        <svg className="cx-lines" aria-hidden="true">{lines.map((l, i) => <path key={i} d={l.d} stroke={l.c} />)}</svg>
        <div className="cx-col">
          {LEFT.map(list)}
          {d.effects.length ? <Card kind="event" title="After events" note="average change 3 years on">
            <ul className="cx-list">{d.effects.map((e) => <li key={e.kind}><Link href={e.href}>{e.name}</Link>
              <span className="muted">{e.effect === null ? "–" : `${e.effect > 0 ? "+" : "−"}${Math.abs(e.effect).toFixed(2)}${e.unit?.startsWith("%") ? "%" : e.unit?.includes("percentage point") ? " pts" : ` ${e.unit ?? ""}`}`}{e.n ? ` · ${fmt(e.n)} events` : ""}</span></li>)}</ul>
          </Card> : null}
        </div>
        <div className="cx-mid">
        <div className="cx-centre">
          <span className="muted small">{d.kind_name}{d.area ? ` · ${d.area}` : ""}{d.unit ? ` · ${d.unit}` : ""}</span>
          <b>{d.name}</b>
          {d.detail && d.kind !== "indicator" ? <span className="small ink-2">{d.detail}</span> : null}
          <span className="small muted">{[
            d.counts.links ? `${d.counts.links} moving with it` : "", d.counts.effects ? `${d.counts.effects} event effect${d.counts.effects > 1 ? "s" : ""}` : "",
            d.counts.forecasts ? `${d.counts.forecasts} forecasts` : "", d.counts.places ? `${d.counts.places} places in the app` : "",
            d.counts.news ? `${d.counts.news} in the news` : "",
          ].filter(Boolean).join(" · ") || "Nothing linked yet"}</span>
          <Link href={d.href} className="small">Open its page</Link>
        </div>
          <div className="card cx-forecasts">
          <h3 className="cx-fh">Forecasts on it <small>{d.forecasts.length}</small></h3>
          {d.forecasts.length ? <ul className="cx-fc">{d.forecasts.map((f, i) => (
            <li key={`${f.id}-${i}`}>
              <div><Link href={f.href}><b>{f.name}</b></Link> <span className="chip cx-role">{f.role}</span>{f.scored ? <Link className="chip" href="/predictions?tab=record" title="Back-tested and checked as figures come in">scored</Link> : null}</div>
              {f.note ? <div className="small ink-2">{f.note}</div> : null}
              {f.what ? <div className="small muted">{f.what}</div> : null}
              {f.items.length ? <ul className="cx-list small">{f.items.map((x) => <li key={x.title}>
                {x.url ? <a href={x.url} target="_blank" rel="noreferrer">{x.title}</a> : x.title}
                <span className="muted">{x.chance !== null ? `${Math.round(x.chance * 100)}%` : ""} {x.site}</span></li>)}</ul> : null}
            </li>))}</ul> : <p className="muted small">No forecast model reads or forecasts this yet.</p>}
        </div>
          <div className="card cx-newscard">
          <h3 className="cx-fh">In the news <small>{d.news.length}</small></h3>
          {d.news.length ? <ul className="cx-news">{d.news.map((n) => <li key={`${n.date}-${n.headline}`}>
            <span className="muted small">{n.date} · {n.outlet}</span>
            {n.url ? <a href={n.url} target="_blank" rel="noreferrer">{n.headline}</a> : <span>{n.headline}</span>}
          </li>)}</ul> : <p className="muted small">No kept news names it. News is read from Wikipedia Current events, GDELT and the news feeds (Discover &gt; News); headlines are matched on the thing&apos;s name and its other names.</p>}
        </div>
        </div>

        <div className="cx-col">
          {d.moves.length ? <Card kind="indicator" title="Moves with" note={`${fmt(d.moves_total)} found by the scan`}>
            <ul className="cx-list">{moves.map((m) => <Row key={m.id} it={m} open={open} right={<>
              {m.lead && m.lead !== "both ways" ? <span className="cx-lead">{m.lead === "this first" ? `${firstWord(d.name)} first` : "it first"}{m.lag && m.lag > 1 ? ` by ${m.lag} yrs` : ""}</span> : null}
              {" "}<Link href={m.pair_href} title={`Seen in ${m.countries ?? "?"} countries`}>r {m.r === null ? "–" : m.r.toFixed(2)}</Link></>} />)}</ul>
            {d.moves.length > 8 && <button className="link small" onClick={() => setMore(!more)}>{more ? "Fewer" : `All ${d.moves.length}`}</button>}
          </Card> : d.kind === "indicator" ? <Card kind="indicator" title="Moves with" note="none yet">
            <p className="small muted">The relationship scan has not found links for this figure. It tests the figures switched on by default with enough countries and years; switch it on under Indicators to have it tested after the next refresh.</p>
          </Card> : null}
          {d.area_links?.length ? <Card kind="area" title="Moves with other areas" note="pairs of figures">
            <ul className="cx-list">{d.area_links.slice(0, 10).map((a) => <li key={a.id}><button className="link" onClick={() => open(a.id)}>{a.name}</button><span className="muted">{a.n} pairs</span></li>)}</ul>
          </Card> : null}
          {RIGHT.map(list)}
        </div>
      </div>
    </Grid>
  );
}

// ----------------------------------------------------------------------------- C: search
function SearchView({ q, setQ, open }: { q: string; setQ: (q: string) => void; open: (id: string) => void }) {
  const [text, setText] = useState(q);
  const [d, setD] = useState<CxSearch | null>(null);
  useEffect(() => {
    const t = setTimeout(() => {
      if (text.trim() !== q) setQ(text.trim());
      if (text.trim()) cxApi.search(text.trim()).then(setD).catch(() => setD(null));
      else setD(null);
    }, 250);
    return () => clearTimeout(t);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Grid>
      <div className="controls">
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Copper, fertility, recession, ports…"
          aria-label="Search the web of connections" style={{ minWidth: "min(100%, 22em)" }} autoFocus />
        {d && <span className="small muted">{fmt(d.total)} things in {d.groups.length} kinds</span>}
      </div>
      {d && !d.total && <p className="muted">Nothing called “{d.q}”.</p>}
      <div className="cx-res">{d?.groups.map((g) => (
        <Card key={g.kind} kind={g.kind} title={g.label} note={fmt(g.total)}>
          <ul className="cx-list">{g.items.map((it) => <Row key={it.id} it={it} open={open} right={<>{it.detail}{it.links ? ` · ${it.links} links` : ""}</>} />)}</ul>
        </Card>))}</div>
    </Grid>
  );
}

export default function ConnectionsPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><ConnectionsView /></Suspense>;
}

