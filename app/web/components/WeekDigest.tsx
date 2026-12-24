"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import BriefCard from "@/components/BriefCard";
import Grid from "@/components/Grid";
import { openAsk, type AskPart } from "@/lib/ai";
import { digestApi, type Digest, type NewsdeskWeek } from "@/lib/briefing";
import { formatValue, dayText } from "@/lib/format";
import { useSettings } from "@/lib/settings";

// Briefing > Week: one Monday-to-Sunday week on one page, kept once the week is over, with an
// AI summary on request and a print button (Print to PDF in the browser's print box). No email.
export default function WeekDigest() {
  const s = useSettings();
  const [weeks, setWeeks] = useState<{ kept: string[]; last_complete: string; this_week: string } | null>(null);
  const [week, setWeek] = useState<string | undefined>(undefined);
  const [d, setD] = useState<Digest | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { digestApi.list().then(setWeeks).catch(() => {}); }, [d?.week]);
  useEffect(() => {
    let live = true;
    setD(null);
    digestApi.get(week).then((x) => { if (live) { setD(x); setError(null); } }).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [week]);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Making the week&apos;s digest…</p>;
  const nm = (id: string) => d.names[id] ?? id;
  const choices = weeks ? [...new Set([weeks.this_week, weeks.last_complete, ...weeks.kept])] : [d.week];
  const label = (w: string) => (weeks && w === weeks.this_week ? `${w} (so far)` : w);
  const text = (): AskPart[] => [
    { key: "changed", kind: "data", label: "Figures that changed", text: d.changed.map((c) => `${nm(c.entity_id)}: ${c.name} ${c.y} now ${formatValue(c.now, c.unit)}${c.before !== null ? ` (was ${formatValue(c.before, c.unit)})` : " (new)"}`).join("\n") || "none" },
    { key: "finds", kind: "data", label: "Discover finds", text: d.finds.map((f) => `${f.title}. ${f.detail}`).join("\n") || "none" },
    { key: "crowd", kind: "data", label: "Crowd moves", text: d.crowd.map((c) => `${c.title}: ${Math.round(c.chance * 100)}% (${c.change >= 0 ? "+" : ""}${Math.round(c.change * 100)} points)`).join("\n") || "none" },
    { key: "preds", kind: "data", label: "Predictions", text: d.predictions.map((p) => `${p.question} (${p.who}): ${p.state}${p.score?.hit !== undefined ? (p.score.hit ? ", right" : ", wrong") : ""}`).join("\n") || "none" },
    { key: "cw", kind: "data", label: "CrisisWatch changes", text: d.crisiswatch.map((c) => c.title).join("\n") || "none" },
    { key: "events", kind: "events", label: "Events", text: d.events.map((e) => `${dayText(e.date)} ${e.title}`).join("\n") || "none" },
    { key: "news", kind: "data", label: "Top news", text: d.news.map((n) => `${dayText(n.date)} ${n.title}`).join("\n") || "none" },
    ...(d.newsdesk ? [{ key: "newsdesk", kind: "data" as const, label: "Newsdesk's week", text: [
      d.newsdesk.ai?.overview ?? "", ...(d.newsdesk.ai?.points ?? []).map((p) => `- ${p}`),
      "Top stories: " + d.newsdesk.top.map((t) => `${t.title} (${t.outlets ?? 0} outlets)`).join("; "),
      "Storylines rising: " + (d.newsdesk.rising.map((r) => r.title).join("; ") || "none"),
      "Gone quiet: " + (d.newsdesk.quiet.map((r) => r.title).join("; ") || "none"),
      ...(d.newsdesk.found ?? []).map((k) => `${k.name}: ${k.lines.join("; ")}`)].filter(Boolean).join("\n") }] : []),
  ];
  const summarise = () => openAsk({ title: `The week ${dayText(d.from)} to ${dayText(d.to)}`, parts: text(), send: true,
    question: "Summarise this week for me in a few short paragraphs: what changed, what matters most for my key countries, and what to watch next week." });
  return (
    <div className="digest">
      <div className="title-row no-print">
        <label className="small">Week <select value={week ?? d.week} onChange={(e) => setWeek(e.target.value)}>
          {choices.map((w) => <option key={w} value={w}>{label(w)}</option>)}</select></label>
        <span className="muted small">{dayText(d.from)} to {dayText(d.to)}{d.kept ? `, kept ${dayText(d.made)}` : d.complete ? "" : ", so far (worked out each time)"}</span>
        <span className="spacer" />
        {s.ai_enabled && <button className="small" onClick={summarise} title="Ask the local AI for a short summary of the week">Summarise with AI</button>}
        <button className="small" onClick={() => window.print()} title="Print it, or choose Save as PDF in the print box">Print or save as PDF</button>
      </div>
      <h2 className="print-only">Week {dayText(d.week)}: {d.from} to {dayText(d.to)}</h2>
      <Grid className="two">
        <section className="card">
          <h3>New figures</h3>
          {d.sources.length === 0 ? <p className="muted small">No source loaded new figures this week.</p> : (
            <p className="small">{d.sources.length} source{d.sources.length === 1 ? "" : "s"} loaded new figures: {d.sources.slice(0, 12).map((x) => x.source_id).join(", ")}{d.sources.length > 12 ? "…" : ""}. <Link href="/data">Data status</Link></p>
          )}
          {d.changed.length > 0 && (
            <table className="small summary-table">
              <thead><tr><th>Country</th><th>Figure</th><th className="num">Year</th><th className="num">Now</th><th className="num">Was</th></tr></thead>
              <tbody>{d.changed.slice(0, 30).map((c, i) => (
                <tr key={i}><td>{nm(c.entity_id)}</td><td>{c.name}</td><td className="num">{c.y}</td>
                  <td className="num">{formatValue(c.now, c.unit)}</td><td className="num">{c.before === null ? "new" : formatValue(c.before, c.unit)}</td></tr>
              ))}</tbody>
            </table>
          )}
          <p className="caption">Headline figures of your key countries ({d.key_countries.map(nm).join(", ")}) whose newest edition differs from the one before.</p>
        </section>
        <section className="card">
          <h3>Predictions</h3>
          {d.predictions.length === 0 ? <p className="muted small">None came due or were settled this week.</p> : (
            <ul className="small">{d.predictions.map((p) => (
              <li key={p.id}><b>{p.state === "settled" ? (p.score?.hit === undefined ? "Settled" : p.score.hit ? "Right" : "Wrong") : "Due"}</b> {dayText(p.day)}: {p.question} <span className="muted">({p.who})</span></li>
            ))}</ul>
          )}
          <h3>Crowd: biggest moves</h3>
          {d.crowd.length === 0 ? <p className="muted small">No big moves.</p> : (
            <ul className="small">{d.crowd.map((c) => (
              <li key={c.key}><Link href={`/crowd/question?key=${encodeURIComponent(c.key)}`}>{c.title}</Link>: {Math.round(c.chance * 100)}%
                {" "}<span className={c.change >= 0 ? "up" : "down"}>({c.change >= 0 ? "+" : ""}{Math.round(c.change * 100)} points)</span> <span className="muted">{c.site}</span></li>
            ))}</ul>
          )}
        </section>
      </Grid>
      {d.newsdesk && <NewsdeskWeekCard w={d.newsdesk} names={d.names} />}
      <Section title="Surprises and finds" cards={d.finds} names={d.names} empty="Discover saw nothing new this week." />
      <Section title="CrisisWatch changes" cards={d.crisiswatch} names={d.names} empty="No CrisisWatch month out this week." />
      <Section title="Events" cards={d.events} names={d.names} empty="No events this week." />
      <Section title="Top news" cards={d.news} names={d.names} empty="No news kept for this week." />
      {d.notes.length > 0 && <p className="caption">{d.notes.join("; ")}</p>}
      <p className="caption no-print">Made on the first visit after the week ends and kept (Settings &gt; Briefing). Nothing is emailed.</p>
    </div>
  );
}

// Newsdesk's own write-up of the week: its local model's overview and points, the week's totals, the top stories
// and the storylines that rose or went quiet, each linking to Newsdesk.
function NewsdeskWeekCard({ w, names }: { w: NewsdeskWeek; names: Record<string, string> }) {
  const t = w.totals ?? {};
  const out = (href: string | null, text: string) => href ? <a href={href} target="_blank" rel="noreferrer">{text}</a> : <>{text}</>;
  return (
    <section className="card">
      <div className="title-row"><h3 style={{ margin: 0 }}>The week in the news (Newsdesk)</h3><span className="spacer" />
        {w.link && <a className="small no-print" href={w.link} target="_blank" rel="noreferrer">Full report in Newsdesk</a>}</div>
      <p className="muted small" style={{ marginTop: 4 }}>{[t.articles != null && `${t.articles.toLocaleString()} articles`, t.outlets != null && `${t.outlets} outlets`,
        t.languages != null && `${t.languages} languages`, t.stories != null && `${t.stories.toLocaleString()} stories carried by 2+ outlets`,
        t.storylines != null && `${t.storylines} storylines moved`].filter(Boolean).join(" · ")}</p>
      {w.ai?.overview && <p style={{ maxWidth: 860 }}>{w.ai.overview}</p>}
      {(w.ai?.points?.length ?? 0) > 0 && <ul className="small">{w.ai!.points.map((p, i) => <li key={i}>{p}</li>)}</ul>}
      <Grid className="two">
        <div>
          <h4 style={{ margin: "6px 0" }}>Top stories</h4>
          {w.top.length === 0 ? <p className="muted small">None.</p> : (
            <ol className="small">{w.top.map((x) => <li key={x.id}>{out(x.link, x.title)} <span className="muted">{x.outlets ?? 0} outlets{x.countries.length ? ` · ${x.countries.slice(0, 4).map((c) => names[c] ?? c).join(", ")}` : ""}</span></li>)}</ol>)}
        </div>
        <div>
          <h4 style={{ margin: "6px 0" }}>Storylines rising</h4>
          {w.rising.length === 0 ? <p className="muted small">None.</p> : (
            <ul className="small">{w.rising.map((x) => <li key={x.id}>{out(x.link, x.title)} <span className="muted">{x.this_week ?? 0} stories, {x.last_week ?? 0} the week before</span></li>)}</ul>)}
          <h4 style={{ margin: "6px 0" }}>Gone quiet</h4>
          {w.quiet.length === 0 ? <p className="muted small">None.</p> : <ul className="small">{w.quiet.map((x) => <li key={x.id}>{out(x.link, x.title)}</li>)}</ul>}
        </div>
      </Grid>
      {(w.found?.length ?? 0) > 0 && <>
        <h4 style={{ margin: "6px 0" }}>What its checks found</h4>
        <table className="small summary-table"><tbody>{w.found!.map((k) => (
          <tr key={k.kind}><td style={{ whiteSpace: "nowrap" }}><b>{k.name}</b>{k.count != null ? <span className="muted"> ({k.count})</span> : null}</td>
            <td>{k.lines.join("; ")}</td></tr>))}</tbody></table></>}
      <p className="caption">From Newsdesk, the separate news app: many outlets and languages grouped into stories{w.ai?.model ? `; the write-up by its local model (${w.ai.model})` : ""}. Settings &gt; Briefing can turn this off.</p>
    </section>
  );
}

function Section({ title, cards, names, empty }: { title: string; cards: Digest["finds"]; names: Record<string, string>; empty: string }) {
  return (
    <section className="card">
      <h3>{title}</h3>
      {cards.length === 0 ? <p className="muted small">{empty}</p> : <div className="digest-cards">{cards.map((c) => <BriefCard key={c.key} card={c} names={names} compact />)}</div>}
    </section>
  );
}
