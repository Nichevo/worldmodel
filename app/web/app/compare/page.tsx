"use client";

import Flag from "@/components/Flag";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import ChartCard from "@/components/ChartCard";
import Grid from "@/components/Grid";
import SmallMultiples from "@/components/SmallMultiples";
import IndicatorSelect from "@/components/IndicatorSelect";
import Search from "@/components/Search";
import Tabs from "@/components/Tabs";
import { api, type Entity, type Indicator, type SeriesRow } from "@/lib/api";
import { entityColors } from "@/lib/look";
import { formatValue } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { COMPARE_VIEWS } from "@/lib/views";
import { useView } from "@/lib/tab";
import TwoPeriods from "@/components/analysis/TwoPeriods";

const MAX = 8; // one categorical colour each; more would need folding or small multiples

function Compare() {
  const router = useRouter();
  const params = useSearchParams();
  const [tab] = useView<"places" | "periods">(COMPARE_VIEWS);
  // both views keep their choices in the address, so switching between them loses neither
  const put = (next: Record<string, string>, how: "push" | "replace" = "replace") => {
    const q = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(next)) if (v) q.set(k, v); else q.delete(k);
    router[how](`/compare?${q.toString().replaceAll("%2C", ",")}`, { scroll: false });
  };
  const pp = { entity: params.get("entity") || "NZL", a: params.get("a") || "1990-1999", b: params.get("b") || "2010-2019",
    event: params.get("event") || "", peers: params.get("peers") || "oecd" };
  const setPeriods = (n: Partial<typeof pp>) => {
    put({ ...pp, ...n, tab: "periods" });
  };
  const ids = useMemo(() => (params.get("ids") || "NZL,AUS").split(",").filter(Boolean).slice(0, MAX), [params]);
  const indicatorId = params.get("indicator") || "tfr";
  // One chart with a line each, or one small chart each on the same scale.
  const view = params.get("view") === "multiples" ? "multiples" : "one";
  const [entities, setEntities] = useState<Entity[]>([]);
  const [indicators, setIndicators] = useState<Indicator[]>([]);
  const [latest, setLatest] = useState<SeriesRow[]>([]);

  useEffect(() => {
    api.entities().then(setEntities);
    api.indicators().then((l) => setIndicators(l.filter((i) => i.available && !i.breakdowns && (i.enabled || i.indicator_id === indicatorId))));
  }, []);

  const names = useMemo(() => new Map(entities.map((e) => [e.entity_id, e.short_name])), [entities]);
  const named = useMemo(() => ids.map((id) => ({ id, name: names.get(id) ?? id })), [ids, names]);
  const indicator = indicators.find((i) => i.indicator_id === indicatorId);

  const update = (next: string[], ind = indicatorId, v = view) =>
    put({ ids: next.join(","), indicator: ind, view: v === "multiples" ? "multiples" : "", tab: "" });
  // Colours come from the page's CSS, which the server cannot read: worked out after the page
  // opens, or the swatches stayed blank (React does not patch a mismatched style).
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const colours = useMemo(() => (mounted ? entityColors(ids) : []), [mounted, ids]);

  useEffect(() => {
    if (!indicator || !names.size) return;
    // (logged once per indicator and set of countries)
    logHistory({ kind: "page", title: `Compare ${ids.map((id) => names.get(id) ?? id).join(", ")}: ${indicator.name}`,
      url: `/compare?ids=${ids.join(",")}&indicator=${indicator.indicator_id}`, indicator: indicator.indicator_id, detail: "compare" });
  }, [indicator, ids, names]);

  useEffect(() => {
    if (!indicator) return;
    api.series(indicator.indicator_id, ids).then((rows) => {
      const last = new Map<string, SeriesRow>();
      for (const r of rows) if (r.status === "E") last.set(r.entity_id, r);
      setLatest([...last.values()].sort((a, b) => b.value - a.value));
    });
  }, [indicator, ids]);

  const tabs = <Tabs page={COMPARE_VIEWS} tab={tab} onPick={(t) => put({ tab: t === "places" ? "" : t }, "push")} />;
  if (tab === "periods") return (
    <Grid>
      <h1 style={{ marginBottom: 0 }}>Compare</h1>
      {tabs}
      <p className="ink-2" style={{ margin: 0 }}>One country or group in two spans of years, or before and after one of its events.</p>
      <TwoPeriods {...pp} set={setPeriods} />
    </Grid>
  );

  return (
    <Grid>
      <h1 style={{ marginBottom: 0 }}>Compare</h1>
      {tabs}
      <p className="ink-2" style={{ margin: 0 }}>Pick up to {MAX} countries, regions or blocs and one indicator.</p>
      <div className="controls">
        <label>
          Indicator{" "}
          <IndicatorSelect indicators={indicators} value={indicatorId} onChange={(id) => update(ids, id)} />
        </label>
        <div style={{ width: 280 }}>
          <Search
            placeholder={ids.length >= MAX ? `Up to ${MAX} at once` : "Add a country, region or bloc"}
            kinds={["entity"]}
            onPick={(h) => ids.length < MAX && !ids.includes(h.id) && update([...ids, h.id])}
          />
        </div>
      </div>
      <div>
        {named.map((e, i) => (
          <span className="chip" key={e.id}>
            <span className="swatch" style={{ background: colours[i] }} />
            <Link href={`/entity/${e.id}`}><Flag id={e.id} size={12} />{e.name}</Link>
            <button aria-label={`Remove ${e.name}`} onClick={() => update(ids.filter((x) => x !== e.id))}>×</button>
          </span>
        ))}
      </div>
      {named.length > 1 && (
        <div className="seg small" role="group" aria-label="How to draw" style={{ justifySelf: "start" }}>
          <button className={view === "one" ? "on" : ""} aria-pressed={view === "one"} onClick={() => update(ids, indicatorId, "one")}>One chart</button>
          <button className={view === "multiples" ? "on" : ""} aria-pressed={view === "multiples"} onClick={() => update(ids, indicatorId, "multiples")}
            title="One small chart each, on the same scale">Small multiples</button>
        </div>
      )}
      {indicator && named.length > 0 && (view === "multiples" && named.length > 1
        ? <SmallMultiples indicator={indicator} entities={named} />
        : <ChartCard indicator={indicator} entities={named} height={380} />)}
      {indicator && latest.length > 0 && (
        <div className="card">
          <h3>Latest estimate, ranked</h3>
          <table>
            <thead><tr><th>#</th><th>Name</th><th className="num">{indicator.name}</th><th className="num">Year</th></tr></thead>
            <tbody>
              {latest.map((r, i) => (
                <tr key={r.entity_id}>
                  <td>{i + 1}</td>
                  <td><Link href={`/entity/${r.entity_id}`}><Flag id={r.entity_id} />{names.get(r.entity_id) ?? r.entity_id}</Link></td>
                  <td className="num">{formatValue(r.value, indicator.unit, indicator.decimals)}</td>
                  <td className="num">{r.period}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Grid>
  );
}

export default function ComparePage() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <Compare />
    </Suspense>
  );
}
