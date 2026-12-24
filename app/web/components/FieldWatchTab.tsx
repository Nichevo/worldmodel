"use client";

// Satellite > My fields: your fields' greenness (NDVI) from every clear Sentinel-2 picture this
// year against the same weeks of the three years before, with flags (possibly bare, greener than
// usual, sudden drop), each with how sure and why, and your marks on the flags.

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import type * as echarts from "echarts";
import EChart from "@/components/EChart";
import { Guarded } from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import { useSettings } from "@/lib/settings";
import {
  addField, checkField, CONF_LABEL, confClass, type FieldDetail, fieldDetail, fieldList, type FieldRow, type Mark, removeField, renameField, setWatchMark, watchMarks,
} from "@/lib/watches";
import { timeText, utc, dayText } from "@/lib/format";

type List = Awaited<ReturnType<typeof fieldList>>;
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const flagColour = (f: FieldRow) => (!f.flags.length ? "#868e96" : f.flags.some((x) => x.flag !== "greener") ? "#e8590c" : "#2b8a3e");

function FieldChart({ d }: { d: FieldDetail }) {
  const option = useMemo(() => (): echarts.EChartsOption => {
    const yearAgo = Date.now() - 365 * 86_400_000;
    // the past years' readings moved forward to this year's dates, so they line up by time of year
    const past = d.past.map((p) => {
      const t = new Date(p.day).getTime();
      const yrs = Math.ceil((yearAgo - t) / (365.25 * 86_400_000));
      return [t + Math.max(1, yrs) * 365.25 * 86_400_000, p.ndvi];
    }).sort((a, b) => a[0] - b[0]);
    return {
      grid: { left: 48, right: 16, top: 30, bottom: 40 },
      legend: { top: 0, data: ["This year", "Usual (past years' median)", "Past years' pictures"] },
      tooltip: { trigger: "axis" },
      xAxis: { type: "time" },
      yAxis: { type: "value", min: -0.1, max: 1, name: "Greenness (NDVI)", nameLocation: "middle", nameGap: 34 },
      series: [
        { name: "Past years' pictures", type: "scatter", symbolSize: 4, itemStyle: { color: "#adb5bd" }, data: past },
        { name: "Usual (past years' median)", type: "line", showSymbol: false, connectNulls: true, lineStyle: { type: "dashed", color: "#868e96" },
          data: d.line.filter((p) => p.usual != null).map((p) => [p.day, p.usual]) },
        { name: "This year", type: "line", symbolSize: 6, lineStyle: { width: 3, color: "#2b8a3e" }, itemStyle: { color: "#2b8a3e" },
          data: d.line.map((p) => [p.day, p.ndvi]) },
      ],
    };
  }, [d]);
  return <EChart option={option} height={280} label={`Greenness of ${d.name} this year against past years`} />;
}

export default function FieldWatchTab({ focus }: { focus?: string | null }) {
  const s = useSettings();
  const map = useRef<maplibregl.Map | null>(null);
  const [list, setList] = useState<List | null>(null);
  const [open, setOpen] = useState<string | null>(focus ?? null);
  const [detail, setDetail] = useState<FieldDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [size, setSize] = useState(200);
  const [name, setName] = useState("");
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const load = () => fieldList().then(setList).catch((e) => setErr(errText(e)));
  const loadMarks = () => watchMarks().then((d) => setMarks(d.marks)).catch(() => undefined);
  useEffect(() => { load(); loadMarks(); }, []);
  useEffect(() => { // while fields are being read, look again now and then
    if (!list?.working) return;
    const t = setTimeout(() => { load(); if (open) fieldDetail(open).then(setDetail).catch(() => undefined); }, 6000);
    return () => clearTimeout(t);
  }, [list]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (open) fieldDetail(open).then(setDetail).catch((e) => setErr(errText(e))); else setDetail(null); }, [open]);
  const fields = list?.fields ?? [];
  const areas = useMemo(() => ({ key: fields.map((f) => `${f.id}${f.flags.length}`).join(","), data: { type: "FeatureCollection" as const, features: fields.map((f) => ({
    type: "Feature" as const, geometry: f.geometry, properties: { key: f.id, color: flagColour(f), opacity: f.id === open ? 0.7 : 0.45, sort: f.id === open ? 2 : 1,
      label: `<b>${f.name}</b>${f.flags[0] ? `<br/>${f.flags[0].label}` : ""}${f.latest ? `<br/>Greenness ${f.latest.ndvi.toFixed(2)} on ${dayText(f.latest.day)}` : ""}` } })) } }), [fields, open]);
  const add = (lng: number, lat: number) => {
    setAdding(false);
    addField({ name: name || "", lon: lng, lat, metres: size }).then((f) => { setName(""); setOpen(f.id); load(); }).catch((e) => setErr(errText(e)));
  };
  const fly = (f: FieldRow) => map.current?.flyTo({ center: [f.lon, f.lat], zoom: Math.max(13, 17 - Math.log2(Math.max(1, Math.sqrt(f.ha) * 10)) ) });
  const flagMark = (f: FieldRow | FieldDetail, flag: string) => marks[`field|${f.id}:${flag}`]?.mark;
  const putMark = (f: FieldRow | FieldDetail, flag: string, conf: string, v: "yes" | "no") =>
    setWatchMark("field", `${f.id}:${flag}`, flagMark(f, flag) === v ? null : v, { confidence: conf, lon: f.lon, lat: f.lat, label: `${f.name} ${flag}` }).then(loadMarks).catch(() => undefined);
  const max = s.watch_fields_max ?? 50;
  return (
    <Guarded>
      <div className="card">
        {s.watch_fields === false && <p className="small warn-text">Field watch is switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        <div className="chips-row small">
          <input placeholder="Name (optional)" value={name} onChange={(e) => setName(e.target.value)} style={{ width: 160 }} />
          <label>a square <select value={size} onChange={(e) => setSize(+e.target.value)}>
            {[50, 100, 200, 400, 800, 1600].map((m) => <option key={m} value={m}>{m >= 1000 ? `${m / 1000} km` : `${m} m`} across</option>)}</select></label>
          <button className={adding ? "on" : ""} onClick={() => setAdding(!adding)} disabled={fields.length >= max}>
            {adding ? "Now click the middle of the field on the map" : "Add a field"}</button>
          <span className="muted">{fields.length} of {max} fields{list?.working ? `; reading pictures for ${list.working}…` : ""}</span>
        </div>
        {err && <p className="small error">{err}</p>}
        <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas} onArea={(k) => setOpen(k)}
          onPoint={adding ? ([lng, lat]) => add(lng, lat) : null}
          onMap={(m) => { map.current = m; if (!m) return; m.once("load", () => {
            if (fields.length) m.fitBounds(fields.reduce((b, f) => [[Math.min(b[0][0], f.lon), Math.min(b[0][1], f.lat)], [Math.max(b[1][0], f.lon), Math.max(b[1][1], f.lat)]],
              [[180, 90], [-180, -90]] as [[number, number], [number, number]]), { padding: 60, maxZoom: 14, duration: 0 });
            else m.jumpTo({ center: [171.75, -43.9], zoom: 11 });
          }); }} /></div>
        <p className="caption">Zoom in close and switch on the satellite picture (Settings &gt; Maps) to place a field. Orange: something flagged that may need a look; green: greener
          than usual; grey: nothing flagged. Fields are read again every {s.watch_fields_days ?? 5} days while the app runs. {list?.attribution ?? ""}.</p>
      </div>

      {!!fields.length && (
        <div className="card">
          <h3>Your fields</h3>
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Field</th><th className="num">Size</th><th>Last clear picture</th><th className="num">Greenness</th><th className="num">Usual then</th><th>Flags</th><th></th></tr></thead>
            <tbody>{fields.map((f) => (
              <tr key={f.id} className={f.id === open ? "selected" : ""}>
                <td><button className="link" onClick={() => { setOpen(f.id); fly(f); }}>{f.name}</button></td>
                <td className="num">{f.ha} ha</td>
                <td>{f.last ?? <span className="muted">{f.checked ? "none clear yet" : "reading…"}</span>}</td>
                <td className="num">{f.latest ? f.latest.ndvi.toFixed(2) : "–"}</td>
                <td className="num">{f.latest?.usual != null ? f.latest.usual.toFixed(2) : "–"}</td>
                <td>{f.flags.length ? f.flags.map((x) => <div key={x.flag}><span className={`chip-conf ${confClass(x.confidence)}`}>{CONF_LABEL[x.confidence]}</span> {x.label}</div>)
                  : <span className="muted">{f.note ?? "nothing flagged"}</span>}</td>
                <td><button className="link small" onClick={() => checkField(f.id).then(load).catch((e) => setErr(errText(e)))}>Read now</button></td>
              </tr>))}</tbody>
          </table></div>
        </div>)}

      {detail && (
        <div className="card">
          <h3>{detail.name} <span className="muted small">{detail.ha} ha · {detail.lat.toFixed(4)}, {detail.lon.toFixed(4)}</span></h3>
          {detail.error && <p className="small error">Last reading failed: {detail.error}</p>}
          {detail.line.length || detail.past.length ? <FieldChart d={detail} /> : <p className="small muted">No clear pictures read yet{list?.working ? " (reading now)" : ""}.</p>}
          <p className="small">{detail.clear} clear pictures this year, {detail.cloudy} too cloudy; {detail.years_past} past years to compare with.
            {detail.checked ? ` Last read ${timeText(utc(detail.checked))}.` : ""}</p>
          {detail.flags.map((x) => (
            <div key={x.flag} className="small" style={{ marginBottom: 6 }}>
              <span className={`chip-conf ${confClass(x.confidence)}`}>{CONF_LABEL[x.confidence]}</span> <b>{x.label}</b>: {x.reasons}{" "}
              <span className="chips-row small" style={{ display: "inline-flex", margin: 0 }}>
                <button className={flagMark(detail, x.flag) === "yes" ? "on" : ""} onClick={() => putMark(detail, x.flag, x.confidence, "yes")}>✓ Looks right</button>
                <button className={flagMark(detail, x.flag) === "no" ? "on" : ""} onClick={() => putMark(detail, x.flag, x.confidence, "no")}>✗ Wrong</button>
              </span>
            </div>))}
          <div className="chips-row small">
            <Link href={`/spotting?tab=thennow&lon=${detail.lon.toFixed(5)}&lat=${detail.lat.toFixed(5)}&z=16`}>Then and now pictures</Link>
            <button className="link" onClick={() => checkField(detail.id).then(load).catch((e) => setErr(errText(e)))}>Read new pictures now</button>
            <button className="link" onClick={() => { const n = prompt("New name", detail.name); if (n) renameField(detail.id, n).then(() => { load(); fieldDetail(detail.id).then(setDetail); }); }}>Rename</button>
            <button className="link" onClick={() => { if (confirm(`Stop watching ${detail.name}? Its readings are dropped.`)) removeField(detail.id).then(() => { setOpen(null); load(); }); }}>Stop watching</button>
          </div>
          <p className="caption">{detail.attribution}.</p>
        </div>)}

      <div className="card">
        <h3>How to read this</h3>
        <ul className="small">
          <li>Greenness (NDVI) runs from about 0 for bare soil to 0.8 or more for thick green crops and pasture. It says green or bare, not which crop.</li>
          <li>A picture counts only when 80% of the field is clear of cloud, cloud shadow and haze, going by the picture&apos;s own scene classification. New Zealand winters can go weeks without one.</li>
          <li>&quot;Usual&quot; is the median of the three past years&apos; clear pictures within 12 days of the same date. A field that changed use (new crop rotation, irrigation, houses) will differ from usual for good reason.</li>
          <li>Flags are possibilities to check, with the reasons: look at the Then and now pictures, and mark them right or wrong.</li>
        </ul>
      </div>
    </Guarded>
  );
}
