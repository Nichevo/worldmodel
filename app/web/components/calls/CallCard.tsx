"use client";

// One prediction, the same card everywhere (Coming up, the Briefing, the country page): the question,
// the call against the usual, its likely range, when it is due, a grade from its record and who made it.
// Solid edge: the app's own models. Dashed: the crowd, experts or you.
import Link from "next/link";
import Flag from "@/components/Flag";
import { actualWords, type Call, callWords, dueWords, type Grade, num, usualWords } from "@/lib/calls";

export function GradeChip({ g }: { g: Grade }) {
  return <span className={`grade-chip ${g.key}`} title={g.text}>{g.label}</span>;
}

export function LastFive({ g }: { g: Grade }) {
  if (!g.last5.length) return null;
  return (
    <span className="last5" title={`Its last ${g.last5.length} scored: ${g.last5.join(", ")}`} aria-label={`Last ${g.last5.length} results`}>
      {g.last5.map((r, i) => <i key={i} className={r}>{r === "right" ? "✓" : "✗"}</i>)}
    </span>
  );
}

/** The call (blue tick), the usual (grey tick), the likely range (band) and, once in, what came (dark dot). */
export function RangeBar({ c }: { c: Call }) {
  if (c.kind === "date") return null;
  const chance = c.kind === "chance";
  const v = Number(c.value);
  const actual = typeof c.actual === "number" ? c.actual : typeof c.actual === "boolean" ? (c.actual ? 1 : 0) : null;
  const xs = chance ? [0, 1] : [v, c.lo, c.hi, c.usual, actual].filter((x): x is number => typeof x === "number" && Number.isFinite(x));
  if (!chance && (xs.length < 2 || c.lo === null)) return null;
  let lo = Math.min(...xs), hi = Math.max(...xs);
  if (!chance) { const pad = (hi - lo) * 0.15 || Math.abs(hi) * 0.05 || 1; lo -= pad; hi += pad; }
  const at = (x: number) => `${Math.max(0, Math.min(100, (100 * (x - lo)) / (hi - lo)))}%`;
  return (
    <div className="call-range" aria-hidden>
      {!chance && c.lo !== null && c.hi !== null && <i className="band" style={{ left: at(c.lo), width: `calc(${at(c.hi)} - ${at(c.lo)})` }} />}
      {chance && <i className="band" style={{ left: 0, width: at(v) }} />}
      {c.usual !== null && <s style={{ left: at(c.usual) }} />}
      <u style={{ left: at(v) }} />
      {actual !== null && !chance && <b style={{ left: at(actual) }} />}
    </div>
  );
}

export default function CallCard({ c, names = {}, compact = false, showOutcome = false }: {
  c: Call; names?: Record<string, string>; compact?: boolean; showOutcome?: boolean;
}) {
  const usual = usualWords(c);
  const range = c.kind === "number" && c.lo !== null && c.hi !== null ? `Likely ${num(c.lo, c.unit, c.decimals)} to ${num(c.hi, c.unit, c.decimals)}` : null;
  const inner = (
    <>
      <div className="call-q">{c.entity && <Flag id={c.entity} />} {c.question}</div>
      <div className="call-v"><span className="call-big">{callWords(c)}</span>{usual && <span className="muted small">{usual}</span>}</div>
      {!compact && <RangeBar c={c} />}
      <div className="call-foot"><span>{range ?? (c.kind === "chance" ? "Chance of yes" : "")}</span><span>{dueWords(c.due)}</span></div>
      {showOutcome && c.state !== "open" && (
        <div className="call-foot"><span>Came: <b>{actualWords(c)}</b></span>
          {c.result && <span className={`grade-chip ${c.result === "right" ? "proven" : "weak"}`}>{c.result === "right" ? "Right" : "Wrong"}</span>}</div>
      )}
      <div className="call-foot"><span className="chips-row"><GradeChip g={c.grade} /><LastFive g={c.grade} /></span>
        <span className="muted" title={c.why.join("\n")}>{c.who}</span></div>
    </>
  );
  const cls = `call-card${c.who_kind !== "app" ? " other" : ""}${c.grade.key === "weak" ? " weak" : ""}${compact ? " compact" : ""}`;
  const title = c.why.length ? `Why: ${c.why.join(" · ")}` : undefined;
  return c.href.startsWith("http")
    ? <a className={cls} href={c.href} target="_blank" rel="noreferrer" title={title}>{inner}</a>
    : <Link className={cls} href={c.href} title={title}>{inner}</Link>;
}

