"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import type { EChartsOption } from "echarts";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import Flag from "@/components/Flag";
import { openAsk } from "@/lib/ai";
import type { BankCrises as Banks } from "@/lib/api";
import { chrome } from "@/lib/charts";
import { cssVar } from "@/lib/colors";

const FIRST = 12; // crises listed before "Show all"

// The IMF's list of systemic banking crises, which runs to last year and covers every country: how many countries were
// in one each year, the latest ones, and which of your key countries are on it.
export default function BankCrises({ d, keys, nameOf }: { d: Banks; keys: string[]; nameOf: (id: string) => string }) {
  const [all, setAll] = useState(false);
  const years = (s: Banks["spells"][number]) => (!s.to ? `${s.from}` : s.to > s.from ? `${s.from} to ${s.to}` : `${s.from}`);
  const peak = d.waves.reduce((a, b) => (b.count > a.count ? b : a));
  const latest = d.spells[0];
  const option = useCallback((): EChartsOption => {
    const base = chrome();
    return {
      ...base,
      grid: { left: 8, right: 12, top: 12, bottom: 4, containLabel: true },
      xAxis: { type: "category", data: d.waves.map((w) => String(w.year)), axisLabel: { color: cssVar("--muted"), interval: 9 }, axisTick: { show: false } },
      yAxis: { type: "value", axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
      tooltip: { ...(base.tooltip as object), trigger: "axis", valueFormatter: (v: unknown) => `${v} ${v === 1 ? "country" : "countries"}` },
      series: [{ type: "bar", name: "In a banking crisis", data: d.waves.map((w) => w.count), itemStyle: { color: "#c0392b" }, barCategoryGap: "20%" }],
    } as EChartsOption;
  }, [d]);
  const mine = keys.map((e) => ({ e, own: d.spells.filter((s) => s.entity_id === e).reverse() }));
  const on = mine.filter((m) => m.own.length), off = mine.filter((m) => !m.own.length);
  return (
    <div className="card" id="bank-crises">
      <div className="card-head">
        <h3 className="finding">Banking crises since {d.years[0]}: most in {peak.year}, with {peak.count} countries; the latest began in {nameOf(latest.entity_id)} in {latest.from}</h3>
        <CardAsk onAsk={() => openAsk({ title: `Systemic banking crises, ${d.years.join(" to ")}`, parts: [{ key: "banks", kind: "data", label: "Country and years (IMF list)",
          text: d.spells.map((s) => `${nameOf(s.entity_id)}: ${years(s)}${s.borderline ? " (borderline)" : ""}`).join("\n") }] })} />
      </div>
      <div className="bank-crises">
        <div>
          <p className="caption" style={{ marginTop: 0 }}>Countries in a systemic banking crisis each year</p>
          <EChart option={option} height={250} label="Countries in a systemic banking crisis by year" />
          <p className="small" style={{ marginBottom: 0 }}>
            {on.map((m) => <span key={m.e}><b>{nameOf(m.e)}</b> {m.own.map(years).join(", ")}. </span>)}
            {off.length > 0 && <span className="ink-2">Not on the list: {off.map((m) => nameOf(m.e)).join(", ")}.</span>}
          </p>
        </div>
        <div>
          <p className="caption" style={{ marginTop: 0 }}>Latest first</p>
          <ul className="bank-list">
            {d.spells.slice(0, all ? undefined : FIRST).map((s) => (
              <li key={`${s.entity_id}${s.from}`}>
                <Link href={`/entity/${s.entity_id}`}><Flag id={s.entity_id} />{nameOf(s.entity_id)}</Link>
                <span className="muted">{years(s)}{s.borderline ? ", borderline" : ""}</span>
              </li>
            ))}
          </ul>
          <button className="link small" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${d.spells.length}`}</button>
        </div>
      </div>
      <p className="caption">Counted when banks were in clear trouble and the state stepped in on a large scale; borderline ones do not quite meet that. A
        crisis is ended after {d.longest} years at the latest. Source: <a href={d.source.url} target="_blank" rel="noreferrer">{d.source.name}</a>. It
        counts by its own rules, so it can differ from Reinhart and Rogoff&apos;s years below, which end in 2016.</p>
    </div>
  );
}
