"use client";

// Pieces shared by the Stress now page and the country card: the bar split by group, the weekly line, the
// breakdown (each part's figure, source, date, scale, weight and points) and the "How the score is made" card.

import Link from "next/link";
import CardAsk from "@/components/CardAsk";
import ResearchNote from "@/components/ResearchNote";
import { openAsk } from "@/lib/ai";
import { GROUP_COLOUR, partValue, stressColour, type StressPart, type StressRow, type StressWorld } from "@/lib/stress";
import { textIn } from "@/lib/look";

type Meta = Pick<StressWorld, "parts" | "groups" | "total_weight" | "together">;

export function GroupBar({ r, groups, width = 120, height = 9 }: { r: StressRow; groups: Meta["groups"]; width?: number | string; height?: number }) {
  return (
    <span title={groups.map((g) => `${g.name}: ${(r.groups[g.id] ?? 0).toFixed(1)}`).join("\n")}
      style={{ display: "inline-flex", width, height, background: "var(--surface-2, #eee)", borderRadius: 4, overflow: "hidden", verticalAlign: "middle" }}>
      {groups.map((g) => <i key={g.id} style={{ display: "block", height: "100%", width: `${(r.groups[g.id] ?? 0) * 10}%`, background: GROUP_COLOUR[g.id] ?? "#999" }} />)}
    </span>
  );
}

export function GroupKey({ groups, values }: { groups: Meta["groups"]; values?: Record<string, number> }) {
  return (
    <span className="small" style={{ display: "inline-flex", gap: "4px 12px", flexWrap: "wrap" }}>
      {groups.map((g) => <span key={g.id} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
        <i style={{ width: 10, height: 10, borderRadius: 2, background: GROUP_COLOUR[g.id] ?? "#999", display: "inline-block" }} />
        {g.name}{values ? ` ${(values[g.id] ?? 0).toFixed(1)}` : ""}</span>)}
    </span>
  );
}

// Bars, one per week or month, coloured by score.
export function ScoreStrip({ v, labels, height = 36, onPick, picked }: { v: (number | null)[]; labels?: string[]; height?: number;
  onPick?: (i: number) => void; picked?: number | null }) {
  return (
    <span style={{ display: "flex", alignItems: "flex-end", gap: 1, height, minWidth: 0 }}>
      {v.map((x, i) => (
        <i key={i} title={`${labels?.[i] ?? ""} ${x == null ? "no score" : x.toFixed(1)}`.trim()} onClick={onPick ? () => onPick(i) : undefined}
          style={{ flex: 1, minWidth: 1, height: `${Math.max(4, (x ?? 0) * 10)}%`, background: x == null ? "var(--border)" : stressColour(x),
            opacity: picked == null || picked === i ? 0.9 : 0.45, cursor: onPick ? "pointer" : undefined, borderRadius: 1,
            outline: picked === i ? "2px solid var(--ink)" : undefined }} />))}
    </span>
  );
}

// The score built up part by part, biggest first.
export function Breakdown({ r, w, name }: { r: StressRow; w: Meta & Partial<StressWorld>; name: string }) {
  const lines = [...w.parts].sort((a, b) => (r.parts[b.id]?.points ?? -1) - (r.parts[a.id]?.points ?? -1));
  const ask = () => openAsk({ title: `Stress now: ${name}`, entity: r.entity_id, parts: [
    { key: "about", kind: "description", label: "How the score is made",
      text: `A 0-10 score: the weighted mean of ${w.parts.length} parts, each on its own 0-10 scale; points = 0-10 score × weight ÷ total weight (${w.total_weight}). Parts with no figure are marked.` },
    { key: "data", kind: "data", label: "The parts", text: `Score ${r.score} (#${r.rank}), ${r.week_change >= 0 ? "+" : ""}${r.week_change} on a week before.\n`
      + lines.map((p) => { const c = r.parts[p.id]; return `${p.name}: ${partValue(p.id, c?.value ?? null, c?.shown)}; ${c?.score == null ? "no figure, left out" : `${c.score}/10, weight ${p.weight}, +${(c.points ?? 0).toFixed(2)} points`} (${p.source}; ${p.upto})`; }).join("\n")
      + (r.jumping.length ? `\nJumped this week: ${r.jumping.join(", ")}` : "") }] });
  const shown = lines.filter((p) => (r.parts[p.id]?.points ?? 0) >= 0.1);
  return (
    <div className="small" style={{ padding: "6px 0" }}>
      <div className="row" style={{ gap: 12, alignItems: "baseline", flexWrap: "wrap" }}>
        <b style={{ fontSize: 26, color: textIn(stressColour(r.score)) }}>{r.score.toFixed(1)}</b>
        <span className="muted">out of 10 · #{r.rank} · {r.week_change > 0 ? "+" : ""}{r.week_change.toFixed(1)} on a week before · {r.known} of {r.of} parts have a figure</span>
        <span className="spacer" />
        <CardAsk onAsk={ask} />
      </div>
      <div style={{ display: "flex", height: 22, borderRadius: 4, overflow: "hidden", margin: "8px 0 2px", border: "1px solid var(--border)" }}>
        {shown.map((p) => { const pts = r.parts[p.id]?.points ?? 0;
          return <i key={p.id} title={`${p.name}: +${pts.toFixed(2)}`} style={{ width: `${(pts / Math.max(r.score, 0.01)) * 100}%`, background: GROUP_COLOUR[p.group] ?? "#999",
            color: "#fff", fontStyle: "normal", fontSize: 11, display: "flex", alignItems: "center", justifyContent: "center", overflow: "hidden",
            whiteSpace: "nowrap", borderRight: "1px solid rgba(255,255,255,0.6)" }}>{pts / Math.max(r.score, 0.01) > 0.12 ? p.name : ""}</i>; })}
      </div>
      <p className="caption" style={{ margin: "0 0 6px" }}>The bar is the score; each piece is one part&apos;s points, coloured by group. Biggest first.</p>
      <div style={{ overflowX: "auto" }}>
        <table className="summary-table">
          <thead><tr><th>Part</th><th>Figure</th><th>Source</th><th>Up to</th><th>Made 0-10 by</th><th className="num">0-10</th><th className="num">Weight</th><th className="num">Points</th></tr></thead>
          <tbody>{lines.map((p) => { const c = r.parts[p.id]; const j = r.jumping.includes(p.id);
            return (
              <tr key={p.id}>
                <td style={{ whiteSpace: "nowrap" }}><i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 2, background: GROUP_COLOUR[p.group] ?? "#999", marginRight: 6 }} />
                  <span title={p.about}>{p.name}</span>{p.research ? <> <ResearchNote at={p.research} label="ⓘ" /></> : null}</td>
                <td style={{ color: j ? "var(--bad, #c92a2a)" : undefined, fontWeight: j ? 600 : undefined }}>
                  {c?.score == null ? <span className="muted">no figure (left out)</span> : partValue(p.id, c.value, c.shown)}{j ? " ↑ this week" : ""}</td>
                <td className="muted">{p.source}</td>
                <td className="muted" style={{ whiteSpace: "nowrap" }}>{p.upto}</td>
                <td className="muted" style={{ minWidth: 200 }}>{p.how}</td>
                <td className="num">{c?.score == null ? "–" : c.score.toFixed(1)}</td>
                <td className="num">{p.weight}</td>
                <td className="num"><b>{c?.points == null ? "–" : c.points.toFixed(2)}</b></td>
              </tr>); })}</tbody>
        </table>
      </div>
      <p className="muted" style={{ margin: "6px 0 0" }}>
        More on {name}: <Link href={`/wars?tab=pressures&country=${r.entity_id}`}>pressures over time</Link>
        {" · "}<Link href={`/entity/${r.entity_id}#fighting`}>fighting by month</Link>
        {" · "}<Link href={`/outlook?tab=trouble`}>trouble ahead</Link>
        {" · "}<Link href={`/entity/${r.entity_id}#advisories`}>travel advice</Link></p>
    </div>
  );
}

// One past month built up from its part scores (no figures are kept for past months, only the 0-10 scores).
export function MonthBreakdown({ parts, scores, month }: { parts: StressPart[]; scores: Record<string, number | null>; month: string }) {
  const used = parts.filter((p) => p.history);
  const tw = used.filter((p) => scores[p.id] != null).reduce((a, p) => a + p.weight, 0) || 1;
  const rows = used.map((p) => ({ p, s: scores[p.id], pts: scores[p.id] == null ? null : (p.weight * (scores[p.id] as number)) / tw }))
    .sort((a, b) => (b.pts ?? -1) - (a.pts ?? -1));
  const total = rows.reduce((a, x) => a + (x.pts ?? 0), 0);
  return (
    <div className="small">
      <b>{month}: {total.toFixed(1)}</b> <span className="muted">from the {used.length} parts that have a past (travel advice, news and Wikipedia attention are left out of past months)</span>
      <table className="summary-table" style={{ marginTop: 4 }}>
        <thead><tr><th>Part</th><th className="num">0-10</th><th className="num">Weight</th><th className="num">Points</th></tr></thead>
        <tbody>{rows.filter((x) => (x.s ?? 0) > 0 || x.s == null).map(({ p, s, pts }) => (
          <tr key={p.id}><td><i style={{ display: "inline-block", width: 9, height: 9, borderRadius: 2, background: GROUP_COLOUR[p.group] ?? "#999", marginRight: 6 }} />{p.name}</td>
            <td className="num">{s == null ? <span className="muted">no figure</span> : s.toFixed(1)}</td><td className="num">{p.weight}</td>
            <td className="num">{pts == null ? "–" : pts.toFixed(2)}</td></tr>))}</tbody>
      </table>
    </div>
  );
}

// What the score is made of, part by part.
export function HowMade({ w, open = false }: { w: StressWorld; open?: boolean }) {
  return (
    <details className="card small" open={open}>
      <summary><b>How the score is made</b> <span className="muted">· {w.parts.length} parts in {w.groups.length} groups, where each figure comes from and up to when</span></summary>
      <p style={{ maxWidth: "80ch" }}><b>Score = the weighted average of the parts, each on its own 0 to 10 scale.</b> The points a part adds are its 0-10 score × its
        weight ÷ the total weight ({w.total_weight}); the points of all parts add up to the score. Counts (deaths, protests, outages, news, attention) use a log
        scale up to a cap, so a little already counts; ratings (CrisisWatch, travel advice) are looked up; pressures use the same &quot;unusual for this country&quot;
        score as What comes before fighting (0 usual, 4 far above) × 2.5, with below usual as 0. A count or rating with nothing recorded counts as 0;
        a measured pressure with no figure for a country (no markets, no exchange rate) is left out of that country&apos;s average and marked, and the row says how
        many parts it has. A part <b>jumps</b> when this week is clearly worse than the four before, a rating was raised, or a pressure crossed &quot;high&quot; this
        month; {w.together} or more jumping is flagged. A signal to look closer, not a forecast.{!w.pressures ? " The pressures are off (Settings), so only the counts and ratings are used." : ""}</p>
      <div style={{ overflowX: "auto" }}>
        <table className="summary-table">
          <thead><tr><th>Group</th><th>Part</th><th>What it counts</th><th>Source</th><th>Up to</th><th>Made 0-10 by</th><th className="num">Weight</th></tr></thead>
          <tbody>{w.groups.flatMap((g) => w.parts.filter((p) => p.group === g.id).map((p, i) => (
            <tr key={p.id}>
              <td>{i === 0 ? <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}><i style={{ width: 10, height: 10, borderRadius: 2, background: GROUP_COLOUR[g.id], display: "inline-block" }} />{g.name}</span> : ""}</td>
              <td style={{ whiteSpace: "nowrap" }}>{p.name}{p.research ? <> <ResearchNote at={p.research} label="ⓘ" /></> : null}</td>
              <td className="words">{p.about}{p.missing === "skip" ? <span className="muted"> Left out where there is no figure.</span> : null}</td>
              <td className="muted words">{p.source}</td><td className="muted" style={{ whiteSpace: "nowrap" }}>{p.upto}</td>
              <td className="muted words">{p.how}</td><td className="num">{p.weight}</td></tr>)))}</tbody>
        </table>
      </div>
      <p className="caption">&quot;Try other weights&quot; at the bottom of the page shows how much the order depends on the weights. <ResearchNote at="page.stress.main" /></p>
    </details>
  );
}
