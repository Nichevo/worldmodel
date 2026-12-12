"use client";

// The "how sure" dot beside a figure: amber for some disagreement between sources, red for
// disputed, blue where sources count different things, striped purple for a disputed kind of
// number, green for solid (only with Settings > How sure marks on every figure). Hovering or
// clicking opens a card with each source's figure, the gap, and why. Rules: lib/sure.ts.
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, type SureFigure } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { MARK_NAMES, gapText, loadSureKinds, loadSureMarks, showsDot, sureOf, type SureState } from "@/lib/sure";
import ResearchNote from "@/components/ResearchNote";

export function sureTitle(s: SureState): string {
  return [s.mark && s.mark !== "one" ? MARK_NAMES[s.mark] : null, s.kind ? `Disputed kind: ${s.kind.name}` : null]
    .filter(Boolean).join(" · ");
}

// A dot for one figure that looks its own marks up (cards and tiles). Tables pass `state`.
export default function SureDot({ indicator, entity, year, state, label = false }: {
  indicator: string; entity: string; year?: number | null; state?: SureState; label?: boolean;
}) {
  const settings = useSettings();
  const [own, setOwn] = useState<SureState | null>(null);
  useEffect(() => {
    if (state || settings.sure_marks === "off") return;
    let on = true;
    Promise.all([loadSureKinds(), loadSureMarks(indicator)]).then(([k, m]) => {
      if (on) setOwn(sureOf(k, m, indicator, entity, year));
    });
    return () => { on = false; };
  }, [indicator, entity, year, state, settings.sure_marks]);
  const s = state ?? own;
  if (!s || !showsDot(s, settings.sure_marks)) return null;
  return <SureMarkDot s={s} indicator={indicator} entity={entity} year={year} label={label} />;
}

export function SureMarkDot({ s, indicator, entity, year, label = false }: {
  s: SureState; indicator: string; entity: string; year?: number | null; label?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [fig, setFig] = useState<SureFigure | null>(null);
  const [err, setErr] = useState(false);
  const shut = useRef<ReturnType<typeof setTimeout> | null>(null);
  const show = () => {
    if (shut.current) clearTimeout(shut.current);
    setOpen(true);
    if (!fig && !err) api.sure(indicator, entity, year ?? undefined).then(setFig).catch(() => setErr(true));
  };
  const hide = () => { shut.current = setTimeout(() => setOpen(false), 180); };
  const cls = s.mark && s.mark !== "one" ? `sure-${s.mark}` : "sure-none";
  return (
    <span className="sure" onMouseEnter={show} onMouseLeave={hide}
      onClick={(e) => { e.preventDefault(); e.stopPropagation(); open ? setOpen(false) : show(); }}>
      <span className={`sure-dot ${cls}${s.kind ? " sure-kind" : ""}`} role="img" aria-label={sureTitle(s)} title={open ? undefined : sureTitle(s)} />
      {label && <span className="sure-label">{sureTitle(s)}</span>}
      {open && (
        <span className="sure-pop" role="dialog" onMouseEnter={show} onMouseLeave={hide} onClick={(e) => e.stopPropagation()}>
          <SureCard fig={fig} s={s} err={err} indicator={indicator} entity={entity} />
        </span>
      )}
    </span>
  );
}

function SureCard({ fig, s, err, indicator, entity }: { fig: SureFigure | null; s: SureState; err: boolean; indicator: string; entity: string }) {
  if (err) return <span className="small muted">The sources could not be read just now.</span>;
  if (!fig) return <span className="small muted">Reading the sources…</span>;
  const mark = fig.mark;
  const first = fig.sources[0]?.source_id;
  return (
    <>
      <b className={`sure-head sure-t-${mark}`}>{MARK_NAMES[mark]}{fig.year ? `, ${fig.year}` : ""}</b>
      {fig.sources.length > 0 && (
        <table className="sure-table"><tbody>
          {fig.sources.map((x) => (
            <tr key={x.source_id}>
              <td>{x.name}</td>
              <td className="num">{formatValue(x.value, fig.unit, fig.decimals)}</td>
              <td className="small muted">{x.repeats ? `repeats ${x.repeats_name}` : x.source_id === first ? "shown" : ""}</td>
            </tr>
          ))}
        </tbody></table>
      )}
      {fig.gap !== null && fig.data_mark !== "one" && fig.data_mark !== "differ" && (
        <span className="sure-line">Gap between independent sources: <b>{gapText(fig.gap, fig.in_points)}</b></span>
      )}
      {fig.data_mark === "one" && (
        <span className="sure-line small muted">{fig.source_count > 1
          ? "Only one independent source has this year, so it can't be checked against another."
          : "Only one source, so it can't be checked against another."}</span>
      )}
      {fig.differ && <span className="sure-line"><b>Measures differ:</b> {fig.differ}</span>}
      {fig.dispute && <span className="sure-line"><b>Why it&apos;s disputed:</b> {fig.dispute}</span>}
      {(fig.kind ?? s.kind) && (
        <span className="sure-line"><b>Disputed kind of number ({(fig.kind ?? s.kind)!.name.toLowerCase()}):</b> {(fig.kind ?? s.kind)!.why}</span>
      )}
      {(fig.dispute || fig.kind || s.kind || s.mark === "disputed") && <span className="sure-line small"><ResearchNote at="page.sureness.disputed" label="Research on uncertain figures" /></span>}
      {fig.source_count > 1 && (
        <Link className="sure-line small" href={`/sources?ind=${encodeURIComponent(indicator)}&e=${encodeURIComponent(entity)}`}>
          Compare the sources over time</Link>
      )}
    </>
  );
}
