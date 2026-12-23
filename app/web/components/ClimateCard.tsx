"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import { api, type ClimateCountry, type Pledges } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { fanOption, lines, stripesOption } from "@/lib/climate";
import { seriesColor } from "@/lib/colors";
import { formatValue } from "@/lib/format";
import { streamHeight, streamOption, streamYears, type StreamPart } from "@/lib/stream";
import StreamDirectionPick, { useStreamDirection } from "@/components/StreamDirection";

// A country's climate on its page: how much warmer it has got, its emissions by gas and
// sector (with the net zero line), what the models project, its biggest disasters and
// what El Niño and La Niña usually bring.

const SSP_NAME: Record<string, string> = { ssp126: "Low emissions (SSP1-2.6)", ssp245: "Middle (SSP2-4.5)", ssp370: "High (SSP3-7.0)", ssp585: "Very high (SSP5-8.5)" };
const STATUS: Record<number, string> = { 4: "achieved", 3: "in law", 2: "in a policy document", 1: "a pledge", 0.5: "proposed" };

export default function ClimateCard({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<ClimateCountry | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [proj, setProj] = useState<"proj_temp" | "proj_rain">("proj_temp");
  const [pledges, setPledges] = useState<Pledges | null>(null);
  useEffect(() => {
    let live = true;
    api.climateCountry(entity).then((r) => live && setD(r)).catch((e) => live && setError(String(e.message || e)));
    api.climatePledges(entity).then((r) => live && setPledges(r)).catch(() => live && setPledges(null));
    return () => { live = false; };
  }, [entity]);
  const nm = (i: string) => d?.names[i]?.name ?? i;
  const temp = d?.temperature.temp_anomaly ?? d?.temperature.nz_temp_anomaly_7station ?? [];
  const tempOpt = useCallback(() => lines(Object.entries(d?.temperature ?? {}).map(([i, pts]) => ({ name: nm(i), points: pts })), "°C", { zero: true }), [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const stripes = useCallback(() => stripesOption(temp), [temp]);
  const gases = useCallback(() => {
    const o = lines(Object.entries(d?.gases ?? {}).map(([i, pts]) => ({ name: nm(i).replace(/ \(.*\)$/, ""), points: pts })), "Mt CO2e", { stack: true, decimals: 1 });
    const nz = d?.net_zero;
    const tot = Object.values(d?.gases ?? {});
    if (nz && tot.length) {
      const lastYear = Math.max(...tot.map((p) => p[p.length - 1]?.[0] ?? 0));
      const sum = tot.reduce((s, p) => s + (p.find((x) => x[0] === lastYear)?.[1] ?? 0), 0);
      (o.series as object[]).push({ type: "line", name: `Straight line to net zero by ${nz.year}`, data: [[lastYear, sum], [nz.year, 0]],
        symbol: "none", lineStyle: { type: "dotted", width: 2 } });
    }
    const pts = (pledges?.pledges ?? []).filter((p) => p.target != null);
    if (pts.length && tot.length) {
      // Climate pledges (NDCs) as points: the base year's emissions cut by the pledge; a range shows as a bar.
      (o.series as object[]).push({ type: "scatter", name: "Climate pledge (NDC)", symbol: "diamond", symbolSize: 11, z: 5,
        data: pts.map((p) => ({ value: [p.year, p.target], name: `${p.year}: ${p.note}` })),
        tooltip: { formatter: (x: { name: string }) => x.name } });
      const ranged = pts.filter((p) => p.target_low != null);
      if (ranged.length) (o.series as object[]).push({ type: "line", name: "Pledge range", symbol: "none", lineStyle: { width: 3, opacity: 0.6 },
        data: ranged.flatMap((p) => [[p.year, p.target], [p.year, p.target_low], [null, null]]), connectNulls: false });
    }
    return o;
  }, [d, pledges]); // eslint-disable-line react-hooks/exhaustive-deps
  // The same gases as a stream: the width is the total, the bands the gases.
  const [gasView, setGasView] = useState<"areas" | "stream">("areas");
  const [dir, setDir] = useStreamDirection();
  const gasParts: StreamPart[] = Object.entries(d?.gases ?? {}).map(([i, pts], k) => ({
    key: i, label: nm(i).replace(/ \(.*\)$/, ""), color: seriesColor(k), values: new Map(pts) }));
  const gasYears = streamYears(gasParts);
  const gasStream = useCallback(() => streamOption(gasParts, { unit: "Mt CO2e", direction: dir, fmt: (v) => `${formatValue(v, "Mt CO2e", 1)} Mt CO2e` }),
    [d, dir]); // eslint-disable-line react-hooks/exhaustive-deps
  const sectors = useCallback(() => lines(Object.entries(d?.sectors ?? {}).map(([i, pts]) => ({ name: nm(i).replace(/^Greenhouse gases from |^New Zealand greenhouse gases from /, ""), points: pts })),
    d?.names[Object.keys(d?.sectors ?? {})[0]]?.unit ?? "", { decimals: 1 }), [d]); // eslint-disable-line react-hooks/exhaustive-deps
  const cons = useCallback(() => lines(["co2_gcp", "co2_consumption"].filter((i) => d?.consumption[i]).map((i) => ({ name: i === "co2_gcp" ? "Made at home" : "Counted where goods are used", points: d!.consumption[i] })),
    "Mt CO2", { decimals: 1 }), [d]);
  const fan = useCallback(() => fanOption(Object.keys(SSP_NAME).filter((s) => d?.projections[`${proj}_${s}`]).map((s) => ({ name: SSP_NAME[s], points: d!.projections[`${proj}_${s}`] })),
    proj === "proj_temp" ? "°C" : "mm"), [d, proj]);
  if (error) return <div className="card"><h3>Climate</h3><p className="error">{error}</p></div>;
  if (!d) return null;
  const any = temp.length || Object.keys(d.gases).length || Object.keys(d.projections).length || d.disasters.length;
  if (!any) return null;
  const hasProj = Object.keys(d.projections).some((k) => k.startsWith(proj));
  const ask = () => openAsk({ title: `${name}: climate`, entity, parts: [{ key: "data", kind: "data", label: "Temperature against normal",
    text: temp.map(([y, v]) => `${y}: ${v.toFixed(2)} °C`).join("\n") }] });
  return (
    <div className="card" id="climate-card">
      <div className="card-head"><h3>Climate <Help note="climate_country" /></h3><span><CardAsk onAsk={ask} /> <Link className="small" href="/climate">Climate page</Link></span></div>
      <Grid className="two">
        {temp.length ? (
          <div>
            <h4>How much warmer</h4>
            <EChart option={tempOpt} height={220} label={`${name} temperature against normal`} />
            <EChart option={stripes} height={60} label={`${name} warming stripes`} />
            <p className="caption">Each year&apos;s temperature against normal; in the stripes, blue is cooler and red warmer than the average of the years shown.</p>
          </div>
        ) : null}
        {Object.keys(d.gases).length ? (
          <div>
            <h4>Emissions by gas{d.net_zero && gasView === "areas" ? `, and net zero by ${d.net_zero.year}` : ""}</h4>
            <div className="chips-row small">
              <div className="seg" role="group" aria-label="Chart">
                <button className={gasView === "areas" ? "on" : ""} aria-pressed={gasView === "areas"} onClick={() => setGasView("areas")}>Areas</button>
                <button className={gasView === "stream" ? "on" : ""} aria-pressed={gasView === "stream"} onClick={() => setGasView("stream")}
                  title="Growth and mix together: the stream's width is the total, the bands are the gases">Stream</button>
              </div>
              {gasView === "stream" && <StreamDirectionPick value={dir} onChange={setDir} />}
            </div>
            {gasView === "areas"
              ? <EChart option={gases} height={240} label={`${name} greenhouse gas emissions`} />
              : <EChart option={gasStream} height={streamHeight(dir, gasYears.length, 280)} label={`${name} greenhouse gas emissions as a stream`} />}
            {d.net_zero ? <p className="caption">Net zero target {d.net_zero.year}{d.net_zero.status != null && STATUS[d.net_zero.status] ? `, ${STATUS[d.net_zero.status]}` : ""}. The dotted line is a straight path to it, for comparison, not the country&apos;s own plan.
              {d.carbon_price.length ? ` Carbon price ${d.carbon_price[d.carbon_price.length - 1][1].toFixed(0)} US$ a tonne (${d.carbon_price[d.carbon_price.length - 1][0]}).` : ""}</p> : null}
            {pledges?.pledges.some((p) => p.target != null) ? <p className="caption">Diamonds: climate pledges under the Paris Agreement ({pledges.pledges.map((p) => p.note).join(" ")}) {pledges.note}</p> : null}
          </div>
        ) : null}
        {Object.keys(d.sectors).length ? (
          <div><h4>Emissions by sector</h4><EChart option={sectors} height={240} label={`${name} emissions by sector`} /></div>
        ) : null}
        {d.consumption.co2_consumption ? (
          <div><h4>Made at home, or counted where goods are used <Help note="climate_consumption" /></h4><EChart option={cons} height={240} label={`${name} production and consumption CO2`} /></div>
        ) : null}
        {hasProj || Object.keys(d.projections).length ? (
          <div>
            <div className="card-head"><h4>Projected to 2100</h4>
              <div className="seg small" role="group" aria-label="Projection">
                <button className={proj === "proj_temp" ? "on" : ""} aria-pressed={proj === "proj_temp"} onClick={() => setProj("proj_temp")}>Temperature</button>
                <button className={proj === "proj_rain" ? "on" : ""} aria-pressed={proj === "proj_rain"} onClick={() => setProj("proj_rain")}>Rainfall</button>
              </div></div>
            {hasProj ? <EChart option={fan} height={240} label={`${name} projections`} /> : <p className="muted small">No projections of this kind stored.</p>}
            <p className="caption">Yearly mean across the country, the median of the climate models (CMIP6) with the middle 80% of them shaded. World Bank Climate Change Knowledge Portal.</p>
          </div>
        ) : null}
        {d.enso && (d.enso.el_nino || d.enso.temp_r != null) ? (
          <div>
            <h4>El Niño and La Niña <Help note="climate_enso" /></h4>
            {d.enso.el_nino ? <p className="small"><b>El Niño:</b> {d.enso.el_nino}</p> : null}
            {d.enso.la_nina ? <p className="small"><b>La Niña:</b> {d.enso.la_nina}</p> : null}
            {d.enso.temp_r != null ? <p className="small ink-2">Over {d.enso.years} years, {name}&apos;s temperature (warming trend taken out) moved with the El Niño index at r = {d.enso.temp_r}
              {Math.abs(d.enso.temp_r) < 0.2 ? ": little link." : d.enso.temp_r > 0 ? ": warmer in El Niño years." : ": cooler in El Niño years."}</p> : null}
          </div>
        ) : null}
      </Grid>
      {d.disasters.length ? (
        <>
          <h4>Largest natural disasters</h4>
          <table className="small">
            <thead><tr><th>When</th><th>What</th><th className="num">Deaths</th><th className="num">Damage</th></tr></thead>
            <tbody>{d.disasters.slice(0, 8).map((x, i) => <tr key={i}><td>{x.start_date.slice(0, 7)}</td><td>{x.url ? <a href={x.url} target="_blank" rel="noreferrer">{x.title}</a> : x.title}</td>
              <td className="num">{x.deaths != null ? Math.round(x.deaths).toLocaleString() : ""}</td>
              <td className="num">{x.damage_usd ? `US$ ${(x.damage_usd / 1e9).toFixed(1)} billion` : ""}</td></tr>)}</tbody>
          </table>
          <p className="caption">By deaths. EM-DAT&apos;s figures where it lists the event (damage in today&apos;s dollars), Wikidata&apos;s otherwise.
            Plane, train and factory accidents are on <Link href="/events">Events</Link>.</p>
        </>
      ) : null}
    </div>
  );
}
