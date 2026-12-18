"use client";

// Story steps from Wars > What comes before fighting: the league table (optionally a few rows), one country's strips
// over its fighting, the map of how many pressures are high, and the watch list now.

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import WorldMap from "@/components/WorldMapLazy";
import { Frame, notLoaded, type Props } from "@/components/story/Frame";
import { PressuresBody } from "@/components/wars/PressuresCard";
import { pressuresApi, scoreColor, times } from "@/lib/pressures";
import type { PressureStepData, Step } from "@/lib/story";

export function PressuresStep(p: Props & { step: Extract<Step, { kind: "pressures" }> }) {
  const st = p.step;
  const router = useRouter();
  const [d, setD] = useState<PressureStepData | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let live = true;
    const done = (x: PressureStepData) => live && setD(x);
    const fail = () => live && setErr(true);
    if (st.view === "check") pressuresApi.check(st.measure, st.where, st.side).then((c) => done({ check: c })).catch(fail);
    else if (st.view === "country") pressuresApi.country(st.entity ?? "SOM", 240).then((c) => done({ country: c })).catch(fail);
    else if (st.view === "map") pressuresApi.map("count", st.month).then((m) => done({ map: m })).catch(fail);
    else pressuresApi.watch().then((w) => done({ watch: w })).catch(fail);
    return () => { live = false; };
  }, [st.view, st.measure, st.where, st.side, st.entity, st.month]);
  const none = err || (d && ((d.check && !d.check.rows.length) || (d.map && !d.map.rows.length) || (d.country && !d.country.strips.length)));
  if (none) return <Frame {...p} sentence={null} data="" missing={notLoaded(["Pressures and fighting (Settings > What comes before fighting, then refresh)"])} />;
  const sentence = d ? st.say(d) : null;
  if (st.view === "check") {
    const rows = (d?.check?.rows ?? []).filter((r) => !st.pick || st.pick.includes(r.id));
    return (
      <Frame {...p} sentence={sentence} data={rows.map((r) => `"${r.label}",${r.ratio},${r.lo},${r.hi},${r.before?.ratio ?? ""},${r.months}`).join("\n")}>
        <table className="small">
          <thead><tr><th>Pressure</th><th style={{ textAlign: "right" }}>Fighting after, against usual</th><th style={{ textAlign: "right" }}>80% range</th>
            <th style={{ textAlign: "right" }}>Before</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.id}><td>{r.label}</td><td className="mono" style={{ textAlign: "right", fontWeight: r.clear ? 600 : 400 }}>{times(r.ratio)}</td>
              <td className="mono muted" style={{ textAlign: "right" }}>{times(r.lo)} to {times(r.hi)}</td>
              <td className="mono muted" style={{ textAlign: "right" }}>{r.before ? times(r.before.ratio) : "–"}</td></tr>))}</tbody>
        </table>
        <p className="caption">{d?.check?.where_label ?? ""}. Fighting in the 6 months after a high month, against the same country&apos;s other months.</p>
      </Frame>
    );
  }
  if (st.view === "country") {
    return (
      <Frame {...p} sentence={sentence} data={(d?.country?.strips ?? []).map((s) => `"${s.label}",${s.scores.filter((v) => v != null && v >= 1.5).length} high months`).join("\n")}>
        <PressuresBody entity={st.entity ?? "SOM"} compact />
      </Frame>
    );
  }
  if (st.view === "map") {
    const values = (d?.map?.rows ?? []).map((r) => ({ entity_id: r.entity_id, value: r.value, status: "", text: `${r.name}: ${r.value} high (${r.shown})` }));
    return (
      <Frame {...p} sentence={sentence} data={(d?.map?.rows ?? []).map((r) => `"${r.name}",${r.value},${r.deaths3}`).join("\n")}>
        <div className="story-map"><WorldMap fill values={values} unit="high" decimals={0} diverging={false} onPick={(id) => router.push(`/wars?tab=pressures&country=${id}`)} /></div>
        <p className="caption">Pressures high at once, {d?.map?.month}. Click a country for its strips.</p>
      </Frame>
    );
  }
  const rows = (d?.watch?.rows ?? []).slice(0, 12);
  return (
    <Frame {...p} sentence={sentence} data={rows.map((r) => `"${r.name}",${r.count},"${r.pressures.map((x) => x.label).join("; ")}",${r.deaths3}`).join("\n")}>
      <table className="small">
        <thead><tr><th>Country</th><th style={{ textAlign: "right" }}>High</th><th>Pressures</th><th style={{ textAlign: "right" }}>Deaths, 3 months</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.entity_id}><td>{r.name}</td><td style={{ textAlign: "right" }}>{r.count}</td>
            <td>{r.pressures.map((x, i) => <span key={x.id}>{i ? " " : ""}<i className="dot" style={{ background: scoreColor(x.score) }} />{x.label.toLowerCase()}</span>)}</td>
            <td style={{ textAlign: "right" }}>{r.deaths3.toLocaleString()}</td></tr>))}</tbody>
      </table>
    </Frame>
  );
}
