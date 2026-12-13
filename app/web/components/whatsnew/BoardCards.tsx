"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import ChartCard from "@/components/ChartCard";
import Flag from "@/components/Flag";
import type { Indicator } from "@/lib/api";
import { fig, news, type BoardCard, type FigureNow } from "@/lib/whatsnew";

// One card of a board: a live chart, a live figure, a country, or a picture of a page with its link.
export function CardView({ card, inds, names }: { card: BoardCard; inds: Map<string, Indicator>; names: Map<string, string> }) {
  if (card.kind === "chart") {
    const ind = inds.get(card.indicator ?? "");
    if (!ind) return <div className="card"><b>{card.title}</b><p className="muted small">Loading…</p></div>;
    return <ChartCard indicator={ind} entities={(card.entities ?? []).map((e) => ({ id: e, name: names.get(e) ?? e }))} height={card.size === "s" ? 200 : 260} />;
  }
  if (card.kind === "figure") return <FigureCard card={card} />;
  if (card.kind === "country") {
    const e = card.entity ?? "";
    return (
      <div className="card">
        <h3><Flag id={e} /> <Link href={`/entity/${e}`}>{names.get(e) ?? card.title ?? e}</Link></h3>
        <p className="small"><Link href={`/entity/${e}#latest`}>Latest figures</Link> · <Link href={`/stress?pick=${e}`}>Stress now</Link> · <Link href={`/?pin=${e}:0`}>On the map</Link></p>
      </div>
    );
  }
  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>{card.href ? <Link href={card.href}>{card.title}</Link> : card.title}</h3>
      {card.picture && <Link href={card.href ?? "#"}><img src={`/api/v1/boards/pictures/${card.id}.png`} alt={card.title} loading="lazy" /></Link>}
      {card.href && <p className="small"><Link href={card.href}>Open the page as it is now</Link></p>}
    </div>
  );
}

function FigureCard({ card }: { card: BoardCard }) {
  const [f, setF] = useState<FigureNow | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    news.figureNow(card.indicator ?? "", card.entity ?? "").then(setF).catch((e) => setErr(String(e.message || e)));
  }, [card.indicator, card.entity]);
  const change = useMemo(() => (f && f.value != null && f.before != null ? f.value - f.before : null), [f]);
  return (
    <div className="card board-figure">
      <div className="small muted">{f ? `${f.indicator_name}, ${f.name}` : card.title}</div>
      {err && <p className="error small">{err}</p>}
      {f && <>
        <div className="big">{fig(f.value, f.unit, f.decimals)}</div>
        <div className="small">{f.period}{change != null && <> · {change >= 0 ? "▲" : "▼"} {fig(Math.abs(change), f.unit, f.decimals)} since {f.before_period}</>}</div>
      </>}
    </div>
  );
}

