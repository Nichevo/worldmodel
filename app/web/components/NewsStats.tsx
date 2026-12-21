"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type NewsStats as Stats } from "@/lib/api";
import { useEntityNames } from "@/lib/flags";

// The news panel's "News in numbers" card, under the article: what kind of news the country had in the
// map's window next to the world's mix, how much day by day, tone, who reported it and which countries came
// up with it. Clicking a kind filters the list beside the article to that kind.

// Fixed colours per kind, strongest for the kinds that mean trouble.
export const KIND_COLOUR: Record<string, string> = {
  conflict: "#b3261e", unrest: "#e07b22", disaster: "#8d5a2b", crime: "#7b4fa0", politics: "#2f62c7",
  economy: "#1b8a4b", health: "#16968f", science: "#4b4fc4", culture: "#d0558f", other: "#a7a49c",
};
export const KIND_LABEL: Record<string, string> = {
  conflict: "War and attacks", unrest: "Protests and unrest", disaster: "Disasters and accidents", crime: "Law and crime",
  politics: "Politics and diplomacy", economy: "Economy and business", health: "Health and environment",
  science: "Science and technology", culture: "Culture and sport", other: "Other",
};
const TROUBLE = new Set(["conflict", "unrest", "disaster"]);
const SOURCE_KIND: Record<string, string> = {
  feeds: "News feeds", wikipedia: "Wikipedia Current events", reliefweb: "ReliefWeb (UN)",
};

const pct = (n: number, of: number) => (of ? Math.round((100 * n) / of) : 0);
const day = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });

const cache = new Map<string, Promise<Stats>>();
function statsOf(entity: string, start: string, end: string): Promise<Stats> {
  const k = `${entity}|${start}|${end}`;
  if (!cache.has(k)) {
    const p = api.newsStats(entity, start, end);
    p.catch(() => cache.delete(k));
    cache.set(k, p);
  }
  return cache.get(k)!;
}

function Bar({ label, counts, keys, total, pick, picked }: {
  label: string; counts: Record<string, number>; keys: string[]; total: number;
  pick?: (k: string) => void; picked?: string;
}) {
  return (
    <div className="ns-bar-row">
      <span className="ns-bar-label">{label}</span>
      <div className="ns-bar" role="img" aria-label={`${label}: ${keys.filter((k) => counts[k]).map((k) => `${k} ${pct(counts[k], total)}%`).join(", ")}`}>
        {keys.filter((k) => counts[k]).map((k) => {
          const w = (100 * counts[k]) / total;
          return (
            <span key={k} style={{ width: `${w}%`, background: KIND_COLOUR[k], opacity: picked && picked !== k ? 0.35 : 1 }}
              title={`${counts[k]} (${pct(counts[k], total)}%)`} onClick={pick ? () => pick(k) : undefined}
              className={pick ? "clickable" : undefined}>
              {w >= 9 ? `${Math.round(w)}%` : ""}
            </span>
          );
        })}
      </div>
    </div>
  );
}

export default function NewsStats({ entity, start, end, type, setType, onStats }: {
  entity: string; start: string; end: string; type: string; setType: (k: string) => void;
  onStats?: (s: Stats) => void;
}) {
  const name = useEntityNames();
  const [s, setS] = useState<Stats | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setS(null);
    setErr(null);
    statsOf(entity, start, end).then((r) => { if (live) { setS(r); onStats?.(r); } })
      .catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [entity, start, end]); // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <section className="news-stats"><p className="small error">News in numbers could not be worked out ({err}).</p></section>;
  if (!s) return <section className="news-stats"><p className="small muted">Counting the news…</p></section>;
  if (!s.total) return null;

  const keys = s.kinds.map((k) => k.key);
  const label = Object.fromEntries(s.kinds.map((k) => [k.key, k.label]));
  const country = name(entity);
  const trouble = keys.filter((k) => TROUBLE.has(k)).reduce((a, k) => a + (s.mine[k] ?? 0), 0);
  const worldTrouble = keys.filter((k) => TROUBLE.has(k)).reduce((a, k) => a + (s.world[k] ?? 0), 0);
  const change = s.before ? Math.round((100 * (s.total - s.before)) / s.before) : null;
  const top = Math.max(1, ...s.series.map((p) => p.n));
  const busiest = s.series.reduce((b, p) => (p.n > b.n ? p : b), s.series[0] ?? { date: start, n: 0, trouble: 0 });
  const pick = (k: string) => setType(type === k ? "" : k);
  const toneTotal = s.tone.bad + s.tone.neutral + s.tone.good;

  return (
    <section className="news-stats" aria-label={`${country}: news in numbers`}>
      <h3>News in numbers <span className="muted small">· {country}, {day(start)} to {day(end)}</span></h3>
      <div className="ns-tiles">
        <div className="ns-tile">
          <b>{s.total.toLocaleString()}</b><span>reports kept</span>
          <span className="muted">{s.before === null ? "nothing kept from before to compare"
            : `${s.before.toLocaleString()} in the same days before${change !== null ? ` (${change >= 0 ? "+" : ""}${change}%)` : ""}`}</span>
        </div>
        <div className="ns-tile">
          <b>{pct(trouble, s.total)}%</b><span>war, unrest or disaster</span>
          <span className="muted">world: {pct(worldTrouble, s.world_total)}% of {s.world_total.toLocaleString()}</span>
        </div>
        {s.rank !== null && (
          <div className="ns-tile">
            <b>#{s.rank}</b><span>of {s.countries} countries</span>
            <span className="muted">by how often named</span>
          </div>
        )}
        <div className="ns-tile">
          <b>{s.n_outlets}</b><span>outlet{s.n_outlets === 1 ? "" : "s"}</span>
          <span className="muted">{toneTotal ? `${pct(s.tone.bad, toneTotal)}% bad news, ${pct(s.tone.good, toneTotal)}% good` : ""}</span>
        </div>
      </div>

      <div className="ns-block">
        <div className="ns-head">Kinds of news <span className="muted small">· click one to list only that kind</span></div>
        <Bar label={country} counts={s.mine} keys={keys} total={s.total} pick={pick} picked={type} />
        <Bar label="World" counts={s.world} keys={keys} total={s.world_total || 1} picked={type} />
        <ul className="ns-legend">
          {keys.filter((k) => s.mine[k] || s.world[k]).map((k) => {
            const mine = pct(s.mine[k] ?? 0, s.total);
            const world = pct(s.world[k] ?? 0, s.world_total);
            const more = mine - world;
            return (
              <li key={k}>
                <button className={type === k ? "on" : ""} disabled={!s.mine[k]} onClick={() => pick(k)}
                  title={s.mine[k] ? `Show only ${label[k].toLowerCase()} in the list` : "None for this country"}>
                  <i style={{ background: KIND_COLOUR[k] }} />
                  <span className="ns-kind">{label[k]}</span>
                  <b>{s.mine[k] ?? 0}</b>
                  <span className="muted">{mine}%</span>
                  <span className={`ns-vs ${Math.abs(more) < 5 ? "muted" : more > 0 ? "up" : "down"}`}
                    title={`Share of the world's news in the same days: ${world}%${Math.abs(more) >= 5 ? (more > 0 ? " (more here than the world)" : " (less here than the world)") : ""}`}>world {world}%</span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      {s.series.length > 1 && (
        <div className="ns-block">
          <div className="ns-head">Reports {s.step === "week" ? "per week" : "per day"}
            <span className="muted small"> · busiest {s.step === "week" ? "week of " : ""}{day(busiest.date)} ({busiest.n}); darker part is war, unrest or disaster</span></div>
          <div className="ns-days" role="img" aria-label={`Reports per ${s.step}`}>
            {s.series.map((p) => (
              <span key={p.date} className="ns-day" title={`${s.step === "week" ? "Week of " : ""}${day(p.date)}: ${p.n} report${p.n === 1 ? "" : "s"}, ${p.trouble} war, unrest or disaster`}>
                <span className="ns-col" style={{ height: `${(100 * p.n) / top}%` }}>
                  <span className="ns-col-trouble" style={{ height: p.n ? `${(100 * p.trouble) / p.n}%` : 0 }} />
                </span>
              </span>
            ))}
          </div>
          <div className="ns-axis small muted"><span>{day(s.series[0].date)}</span><span>tallest bar {top}</span><span>{day(s.series[s.series.length - 1].date)}</span></div>
        </div>
      )}

      <div className="ns-lists">
        {s.outlets.length > 0 && (
          <div><div className="ns-head">Who reported it</div>
            <ul>{s.outlets.map((o) => <li key={o.name}><span>{o.name}</span><b>{o.n}</b></li>)}</ul>
            {s.found_by.length > 1 && <p className="small muted">{s.found_by.map((f) => `${SOURCE_KIND[f.source] ?? f.source} ${f.n}`).join(" · ")}</p>}
          </div>
        )}
        {s.with.length > 0 && (
          <div><div className="ns-head">Countries named with {country}</div>
            <ul>{s.with.map((w) => (
              <li key={w.entity}><Link className="link" href={`/entity/${w.entity}`}>{name(w.entity)}</Link><b>{w.n}</b></li>
            ))}</ul>
          </div>
        )}
      </div>
      <p className="small muted ns-note">Counts every report kept that names {country} (Wikipedia Current events, news feeds, ReliefWeb; not GDELT).
        Kinds come from Wikipedia&apos;s section, else from the words in the headline, so a few will be sorted wrongly.</p>
    </section>
  );
}
