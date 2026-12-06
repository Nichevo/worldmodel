"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import EChart from "@/components/EChart";
import StreamDirectionPick, { useStreamDirection } from "@/components/StreamDirection";
import { api, type SeriesRow } from "@/lib/api";
import { useSavePicture } from "@/lib/cards";
import { cssVar, seriesColor } from "@/lib/colors";
import { formatValue } from "@/lib/format";
import { continentColor, entityColors } from "@/lib/look";
import { streamHeight, streamOption, streamYears, type StreamPart } from "@/lib/stream";

// Population of a group's parts over time as a stream: the world by continent, or a
// continent, region or bloc by its biggest members (the rest as Other). The width is the
// group's people, the bands who they are; UN projections run on to 2100, faded.

const TOP = 7;

function byYear(rows: SeriesRow[]) {
  // One figure a year: an estimate wins over a projection of the same year.
  const m = new Map<number, { v: number; p: boolean }>();
  for (const r of rows) {
    const y = +String(r.period).slice(0, 4);
    const had = m.get(y);
    if (!had || (had.p && r.status === "E")) m.set(y, { v: r.value, p: r.status === "P" });
  }
  return m;
}

export default function PopulationStream({ entity, name }: { entity: string; name: string }) {
  const [parts, setParts] = useState<(StreamPart & { proj: Set<number> })[] | null>(null);
  const [names, setNames] = useState<Map<string, string>>(new Map());
  const [error, setError] = useState<string | null>(null);
  const [dir, setDir] = useStreamDirection();
  const [proj, setProj] = useState(true);
  const pic = useSavePicture();

  useEffect(() => {
    let live = true;
    setParts(null);
    (async () => {
      const members = entity === "world"
        ? await api.memberships({ type: "continent" }).then((rows) => [...new Map(rows.map((r) => [r.group_id, r.group_name])).entries()])
        : await api.memberships({ group: entity }).then((rows) => [...new Set(rows.map((r) => r.member_id))].map((id) => [id, id] as [string, string]));
      if (!members.length) return [];
      const ids = members.map(([id]) => id);
      const rows = await api.series("pop_total", ids);
      const by = new Map<string, SeriesRow[]>();
      for (const r of rows) by.set(r.entity_id, [...(by.get(r.entity_id) ?? []), r]);
      const label = new Map(members);
      if (entity !== "world") {
        // Members' names, for the labels.
        const found = await Promise.all(ids.map((id) => api.entity(id).then((e) => [id, e.short_name || e.name] as [string, string]).catch(() => [id, id] as [string, string])));
        found.forEach(([id, n]) => label.set(id, n));
      }
      if (!live) return [];
      setNames(label);
      let list = ids.map((id) => ({ id, m: byYear(by.get(id) ?? []) })).filter((x) => x.m.size);
      const latest = (m: Map<number, { v: number }>) => { const ks = [...m.keys()].filter((y) => y <= new Date().getFullYear()); return ks.length ? m.get(Math.max(...ks))!.v : 0; };
      list.sort((a, b) => latest(b.m) - latest(a.m));
      let other: Map<number, { v: number; p: boolean }> | null = null;
      if (list.length > TOP + 1) {
        other = new Map();
        for (const x of list.slice(TOP)) for (const [y, r] of x.m) {
          const had = other.get(y);
          other.set(y, { v: (had?.v ?? 0) + r.v, p: !!had?.p || r.p });
        }
        list = list.slice(0, TOP);
      }
      // Big parts nearest the middle line read best; the world keeps its continents in a fixed order.
      if (entity === "world") list.sort((a, b) => (label.get(a.id) ?? "").localeCompare(label.get(b.id) ?? ""));
      const colours = entity === "world" ? list.map((x) => continentColor(label.get(x.id))) : entityColors(list.map((x) => x.id));
      const out = list.map((x, i) => ({ key: x.id, label: label.get(x.id) ?? x.id, color: colours[i] || seriesColor(i),
        values: new Map([...x.m].map(([y, r]) => [y, r.v])), proj: new Set([...x.m].filter(([, r]) => r.p).map(([y]) => y)) }));
      if (other) out.push({ key: "other", label: "Others", color: cssVar("--muted"), values: new Map([...other].map(([y, r]) => [y, r.v])),
        proj: new Set([...other].filter(([, r]) => r.p).map(([y]) => y)) });
      return out;
    })().then((p) => { if (live) { setParts(p); setError(null); } })
      .catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [entity]);

  // Years every part has, so no band appears from nowhere; projections can be cut off.
  const projFrom = useMemo(() => {
    const ys = (parts ?? []).flatMap((p) => [...p.proj]);
    return ys.length ? Math.min(...ys) : undefined;
  }, [parts]);
  const years = useMemo(() => streamYears(parts ?? [])
    .filter((y) => (parts ?? []).every((p) => p.values.has(y)) && (proj || projFrom == null || y < projFrom)), [parts, proj, projFrom]);
  const option = useCallback(() => streamOption(parts ?? [], {
    unit: "people", direction: dir, years, projectedFrom: proj ? projFrom : undefined, projectedLabel: "UN projection",
    fmt: (v) => formatValue(v, "persons"),
  }), [parts, dir, years, proj, projFrom]);

  if (error) return <div className="card"><h3>People by {entity === "world" ? "continent" : "member"}</h3><p className="error small">{error}</p></div>;
  if (parts && (parts.length < 2 || years.length < 2)) return null;
  const what = entity === "world" ? "continent" : "member";
  return (
    <div className="card" id="population-stream">
      <div className="card-head">
        <h3>People by {what}, as a stream</h3>
        {parts && <button className="link small" title="Save this chart as a picture, with its sources"
          onClick={() => pic.save(`People by ${what}: ${name}`, `${years[0]}–${years[years.length - 1]}; the stream's width is the total.`, ["un_wpp"], "population-stream", entity)}>Save picture</button>}
      </div>
      <div className="chips-row small">
        <StreamDirectionPick value={dir} onChange={setDir} />
        {projFrom != null && <label><input type="checkbox" checked={proj} onChange={(e) => setProj(e.target.checked)} /> UN projections</label>}
      </div>
      {!parts ? <p className="muted">Loading…</p>
        : <EChart option={option} height={streamHeight(dir, years.length, 340)} label={`${name}: people by ${what} over time`} onReady={pic.onReady} />}
      <p className="caption">
        The width of each year&apos;s slice is the number of people{entity === "world" ? " in the world" : ` in ${name}`}; each band is one {what}
        {entity === "world" ? "" : ` (the ${TOP} biggest; the rest are Others)`}. Hover for the figures. {proj && projFrom != null ? `From ${projFrom} the stream is the UN's middle projection, faded. ` : ""}
        Source: UN World Population Prospects.
      </p>
    </div>
  );
}
