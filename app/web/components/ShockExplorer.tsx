"use client";

import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import ShockCompare from "@/components/ShockCompare";
import { openAsk } from "@/lib/ai";
import { align, bigMove, shocksApi, type ShockListing, type ShockView } from "@/lib/shocks";

type Props = {
  groups?: string[];          // only the areas of these groups (commodities, economy, currencies, trade); all when left out
  area?: string;              // the area to start on
  entity?: string;            // the country to start on, where the area has countries
  title?: boolean;            // the area's title as the card's heading
  onArea?: (id: string) => void;
};

// A card with the big shocks of one area: pick the area, its series, the country and money of the
// time or after inflation; the timeline with shock bands and "Compare the shocks" (ShockCompare).
export default function ShockExplorer({ groups, area: area0, entity: entity0, title = true, onArea }: Props) {
  const [list, setList] = useState<ShockListing | null>(null);
  const [area, setArea] = useState<string | null>(area0 ?? null);
  const [choice, setChoice] = useState(0);
  const [entity, setEntity] = useState<string | undefined>(entity0);
  const [money, setMoney] = useState<"real" | "nominal">("real");
  const [view, setView] = useState<ShockView | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { shocksApi.list().then(setList).catch((e) => setError(String(e.message || e))); }, []);
  useEffect(() => { if (area0) { setArea(area0); setChoice(0); } }, [area0]);
  useEffect(() => { if (entity0) setEntity(entity0); }, [entity0]);
  const areas = useMemo(() => (list?.areas ?? []).filter((a) => !groups || groups.includes(a.group)), [list, groups?.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = areas.find((a) => a.id === area) ?? areas[0];
  useEffect(() => {
    if (!shown) return;
    let live = true;
    setView(null);
    setError(null);
    const ent = shown.entities.some((e) => e.id === entity) ? entity : undefined;
    shocksApi.area(shown.id, { choice, entity: ent, money }).then((v) => live && setView(v)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [shown?.id, choice, entity, money]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <div className="card"><p className="error">{error}</p></div>;
  if (!list || !shown) return <div className="card"><p className="muted">Loading…</p></div>;
  const pickArea = (id: string) => { setArea(id); setChoice(0); onArea?.(id); };
  const ask = () => {
    if (!view) return;
    const paths = align(view.points, view.shocks, view.window[0], view.window[1], view.measure);
    openAsk({ title: `${view.title}${view.entity !== "world" ? `: ${view.entity_name}` : ""}`, entity: view.entity !== "world" ? view.entity : undefined,
      parts: [{ key: "data", kind: "data", label: "Shocks and what followed", text: paths.map((p) => {
        const m = bigMove(p, view.measure);
        return `${p.shock.start} ${p.shock.title}: ${p.shock.note} Biggest move within ${view.window[1]} months: ${m?.text ?? "none"}.`;
      }).join("\n") },
      { key: "series", kind: "data", label: `${view.choice_label} (${view.unit}), every third month`,
        text: view.points.filter((_, k) => k % 3 === 0).map(([d, v]) => `${d} ${+v.toFixed(3)}`).join("; ") }] });
  };
  const controls = (
    <>
      <select value={shown.id} onChange={(e) => pickArea(e.target.value)} aria-label="Area">
        {Object.entries(list.groups).filter(([g]) => areas.some((a) => a.group === g)).map(([g, name]) => (
          <optgroup key={g} label={name}>{areas.filter((a) => a.group === g).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>
        ))}
      </select>
      {shown.choices.length > 1 && (
        <select value={choice} onChange={(e) => setChoice(+e.target.value)} aria-label="Series">
          {shown.choices.map((c, i) => <option key={c.indicator} value={i}>{c.label}</option>)}
        </select>
      )}
      {shown.entities.length > 0 && (
        <select value={view?.entity ?? shown.entities[0].id} onChange={(e) => setEntity(e.target.value)} aria-label="Country">
          {shown.entities.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
        </select>
      )}
      {shown.money !== "none" && (
        <span className="seg small" role="group" aria-label="Money">
          <button className={money === "real" ? "on" : ""} aria-pressed={money === "real"} onClick={() => setMoney("real")}
            title={shown.money === "usd" ? "After US inflation, in money of the latest month" : "After the country's own inflation"}>Today&apos;s money</button>
          <button className={money === "nominal" ? "on" : ""} aria-pressed={money === "nominal"} onClick={() => setMoney("nominal")}>Money of the time</button>
        </span>
      )}
    </>
  );
  return (
    <div className="card">
      <div className="card-head">
        {title ? <h3>{view?.title ?? shown.title}{view && view.entity !== "world" ? `: ${view.entity_name}` : ""}</h3> : <span />}
        <CardAsk onAsk={ask} />
      </div>
      {!view ? <p className="muted">Loading…</p> : (
        <ShockCompare points={view.points} shocks={view.shocks} measure={view.measure} window={view.window}
          unit={view.money_shown === "real" && view.money_note ? `${view.unit}, today's money` : view.unit}
          label={`${view.title} with its shocks`} controls={controls} />
      )}
      {view && (
        <p className="caption">
          {view.choice_label}{view.entity !== "world" ? `, ${view.entity_name}` : ""}. {view.money_note ? `${view.money_note}. ` : ""}
          {view.chained ? "Chained from growth on the quarter before, so the start of each shock = 100. " : ""}
          {view.inverted ? "Shown as US dollars per unit, so a rise means the currency got stronger. " : ""}
          Shocks typed in with a short note; the band and the comparison cover the same months.
        </p>
      )}
    </div>
  );
}
