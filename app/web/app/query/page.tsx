"use client";

import Grid from "@/components/Grid";
import InsideCard from "@/components/maps/InsideCard";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import AskButton from "@/components/AskButton";
import IndicatorSelect from "@/components/IndicatorSelect";
import PlacePicker, { type Place } from "@/components/PlacePicker";
import AreaMap, { areaText } from "@/components/query/AreaMap";
import ResultChart from "@/components/query/ResultChart";
import ResultTable, { cellText } from "@/components/query/ResultTable";
import { api, type Entity, type Indicator } from "@/lib/api";
import { fileName, saveText } from "@/lib/download";
import { logHistory } from "@/lib/history";
import {
  decodeSpec, EMPTY, encodeSpec, fmtNum, isCond, keyOf, listLayer, OP_LABEL, queryApi, queryHref,
  type AnyCond, type Cond, type Field, type HistoryItem, type Op, type Options, type QueryChange, type Reading, type Result,
  type SavedQuery, type Spec,
} from "@/lib/query";
import { DEFAULT as DEFAULT_WORKSPACE, toQuery } from "@/lib/workspace";
import { timeText, dayText } from "@/lib/format";

// The Query page: type a question in plain words, see how it was read as chips, change any chip,
// and get a table, chart or map. Queries keep in the address (?q=), can be saved, watched for
// changes, saved as a country group, sent to Explore, Highlights or a CSV.
const EXAMPLES: [string, string][] = [
  ["Power stations in New Zealand, Australia and Fiji above 100 MW", "Map items with a size filter"],
  ["Countries with GDP per person above 40000 and population over 5 million", "Two figures at once"],
  ["Power stations by country and fuel, total MW, per million people", "Totals by group, worked out per person"],
  ["Hospitals within 20 km of a coal power plant", "Near another layer"],
  ["Countries in the EU with GDP per person below the G7 average", "Against a group average"],
  ["Top 10% of countries by life expectancy, not in Europe", "Top share, and not"],
  ["Countries where population rose over 10 years by more than 20%", "Change over years"],
  ["Countries with GDP per person above Australia in NZ dollars at today's prices", "Against another country, money in NZ$"],
  ["Which years did NZ inflation pass 5%", "Questions over time"],
  ["Years when New Zealand and Australia had a recession since 1980", "Years with an event going on"],
  ["Elections in New Zealand since 1990", "Events and history"],
  ["Coups by country since 2000", "Events counted by country"],
];

const YEAR_MODES: [string, string][] = [["latest", "Latest"], ["within:3", "Within 3 years"], ["within:5", "Within 5 years"],
  ["within:10", "Within 10 years"], ["chg:5", "Change over 5 years"], ["chg:10", "Change over 10 years"]];
const GROUPS: [string, string][] = [["country", "Country"], ["category", "Kind"], ["continent", "Continent"], ["subregion", "Region"],
  ["income_group", "Income group"], ["parent", "Part of"]];
const TOTALS = ["count", "sum", "mean", "median", "min", "max"];
const TOTAL_LABEL: Record<string, string> = { count: "Count", sum: "Total", mean: "Average", median: "Median", min: "Smallest", max: "Biggest" };
const OPS: Op[] = [">", ">=", "<", "<=", "=", "!=", "between", "top", "bottom", "top_pct", "bottom_pct", "known", "in", "has"];
const MAX_UNDO = 50;

type Tab = "table" | "chart" | "map";

function QueryPage() {
  const router = useRouter();
  const params = useSearchParams();
  const [text, setText] = useState(params.get("t") || "");
  const [spec, setSpecRaw] = useState<Spec>(() => decodeSpec(params.get("q")) ?? EMPTY);
  const [undo, setUndo] = useState<Spec[]>([]);
  const [redo, setRedo] = useState<Spec[]>([]);
  const [reading, setReading] = useState<Reading | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<Tab>(() => (decodeSpec(params.get("q"))?.area ? "map" : "table"));
  const [options, setOptions] = useState<Options | null>(null);
  const [indicators, setIndicators] = useState<Indicator[]>([]);
  const [entities, setEntities] = useState<Entity[]>([]);
  const [saved, setSaved] = useState<SavedQuery[]>([]);
  const [changes, setChanges] = useState<Record<string, QueryChange>>({});
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [savedId, setSavedId] = useState<string | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [help, setHelp] = useState(!params.get("q") && !params.get("t"));
  const [editing, setEditing] = useState<string | null>(null);
  const ran = useRef("");

  useEffect(() => { logHistory({ kind: "page", title: "Query", url: "/query", detail: "page" }); }, []);
  const loadSide = useCallback(() => {
    queryApi.saved().then(setSaved).catch(() => {});
    queryApi.history().then(setHistory).catch(() => {});
    queryApi.changes().then((cs) => setChanges(Object.fromEntries(cs.map((c) => [c.id, c])))).catch(() => {});
  }, []);
  useEffect(() => {
    queryApi.options().then(setOptions).catch((e) => setError(String(e.message || e)));
    api.indicators().then(setIndicators).catch(() => {});
    api.entities().then(setEntities).catch(() => {});
    loadSide();
  }, [loadSide]);

  const names = useMemo(() => Object.fromEntries(entities.map((e) => [e.entity_id, e.short_name || e.name])), [entities]);
  const indName = useMemo(() => Object.fromEntries(indicators.map((i) => [i.indicator_id, i.name])), [indicators]);
  const layer = listLayer(options, spec.list);
  const timeList = spec.list === "years" || spec.list === "events";

  // Every change goes through here, so Undo can step back through the last 50.
  const setSpec = useCallback((next: Spec | ((s: Spec) => Spec)) => {
    setSpecRaw((cur) => {
      const n = typeof next === "function" ? next(cur) : next;
      if (JSON.stringify(n) === JSON.stringify(cur)) return cur;
      setUndo((u) => [...u.slice(-(MAX_UNDO - 1)), cur]);
      setRedo([]);
      return n;
    });
  }, []);

  // The address follows the query, so the page is a link you can keep.
  useEffect(() => {
    const q = encodeSpec(spec);
    const url = queryHref(spec, text);
    if (params.get("q") !== q) router.replace(url, { scroll: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spec]);

  const run = useCallback(async (s: Spec, t: string) => {
    setBusy(true);
    setError(null);
    try {
      const got = await queryApi.run(s, t);
      setResult(got);
      queryApi.history().then(setHistory).catch(() => {});
    } catch (e) {
      setError(String((e as Error).message || e));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    const key = JSON.stringify(spec);
    if (key === ran.current) return;
    const empty = spec.list === "countries" && !spec.in.length && !spec.where.length && !spec.show.length && !spec.group.length && !spec.area;
    if (empty && !params.get("q")) return;
    ran.current = key;
    const t = setTimeout(() => run(spec, text), 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spec]);

  const read = useCallback(async (t: string) => {
    if (!t.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const got = await queryApi.parse(t);
      setReading(got);
      setSavedId(null);
      setSpec(got.spec);
      setHelp(false);
    } catch (e) {
      setError(String((e as Error).message || e));
    } finally {
      setBusy(false);
    }
  }, [setSpec]);

  // ?saved= from a Briefing alert: open that saved query once the list has come.
  const openedSaved = useRef(false);
  useEffect(() => {
    const id = params.get("saved");
    const q = id ? saved.find((x) => x.id === id) : null;
    if (q && !openedSaved.current) {
      openedSaved.current = true;
      openSaved(q);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saved]);

  // ?t= from the Search box or a link: read it once when the page opens.
  useEffect(() => {
    const t = params.get("t");
    if (t && !params.get("q")) read(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const fieldLabel = useCallback((f: Field): string => {
    const yr = f.year && f.year !== "latest"
      ? f.year.startsWith("y:") ? ` in ${f.year.slice(2)}` : f.year.startsWith("chg:") ? ` change over ${f.year.slice(4)} years`
        : f.year.startsWith("within:") ? ` (within ${f.year.slice(7)} years)` : "" : "";
    const [k, rest] = f.f.includes(":") ? [f.f.slice(0, f.f.indexOf(":")), f.f.slice(f.f.indexOf(":") + 1)] : [f.f, ""];
    let base = f.f;
    if (k === "ind") base = indName[rest] || rest;
    else if (k === "city") base = options?.city_figures.find((c) => c.id === rest)?.name || rest;
    else if (k === "prop") base = layer?.fields.find((x) => x.key === rest)?.label || rest.replace(/_/g, " ");
    else if (k === "size") base = layer?.size?.label || "Size";
    else if (k === "category") base = layer?.category || "Kind";
    else if (k === "event") base = `${options?.events.kinds.find((x) => x.id === rest)?.label ?? rest} going on`;
    else base = { name: "Name", country: "Country", population: "People", capital: "Capital", distance: "Distance", near: "Near",
      lat: "Latitude", lon: "Longitude", level: "Kind", parent: "Part of", admin1: "Region", year: "Year" }[k] || k;
    return base + yr + (f.source ? ` (${f.source})` : "");
  }, [indName, options, layer]);

  const valueText = (c: Cond): string => {
    const v = c.value;
    if (c.op === "known") return "";
    if (c.vs) return c.vs.entity ? `${names[c.vs.entity] || c.vs.entity}${c.vs.times && c.vs.times !== 1 ? ` × ${c.vs.times}` : ""}`
      : `${(c.vs.avg ? "average of " + (names[c.vs.avg] || c.vs.avg) : "median of " + (names[c.vs.median!] || c.vs.median))}${c.vs.times && c.vs.times !== 1 ? ` × ${c.vs.times}` : ""}`;
    if (c.op === "between") return `${fmtNum(Number(v))} and ${fmtNum(Number(c.value2))}`;
    if (c.op === "top_pct" || c.op === "bottom_pct") return `${v}%`;
    if (Array.isArray(v)) return v.join(" or ");
    return typeof v === "number" ? fmtNum(v, 3) : String(v ?? "");
  };
  const condText = (c: Cond) => `${c.not ? "not " : ""}${fieldLabel(c.field)} ${OP_LABEL[c.op]} ${valueText(c)}`.trim();

  const back = () => {
    const prev = undo[undo.length - 1];
    if (!prev) return;
    setRedo((r) => [...r, spec]);
    setUndo((u) => u.slice(0, -1));
    setSpecRaw(prev);
  };
  const forward = () => {
    const next = redo[redo.length - 1];
    if (!next) return;
    setUndo((u) => [...u, spec]);
    setRedo((r) => r.slice(0, -1));
    setSpecRaw(next);
  };

  const places = (ids: string[]): Place[] => ids.map((id) => {
    const e = entities.find((x) => x.entity_id === id);
    return { id, name: e ? e.short_name || e.name : id, group: !!e && e.type !== "country" };
  });

  // Swap a figure the words were read as for another the same words could mean.
  const swapIndicator = (from: string, to: string) => {
    const fix = (f: Field): Field => (f.f === `ind:${from}` ? { ...f, f: `ind:${to}` } : f);
    const fixCond = (c: AnyCond): AnyCond => (isCond(c) ? { ...c, field: fix(c.field) } : { any: c.any.map((x) => ({ ...x, field: fix(x.field) })) });
    setSpec((s) => ({ ...s, where: s.where.map(fixCond), show: s.show.map(fix),
      worked: s.worked.map((w) => ({ ...w, a: w.a.replace(`ind:${from}`, `ind:${to}`), b: w.b.replace(`ind:${from}`, `ind:${to}`) })),
      sort: s.sort ? { ...s.sort, by: s.sort.by.replace(`ind:${from}`, `ind:${to}`) } : s.sort }));
  };

  const doSave = async (name: string, group: null | { live: boolean }) => {
    try {
      const body = { name, text, spec, group };
      const got = savedId ? await queryApi.change(savedId, body) : await queryApi.save(body);
      setSavedId(got.id);
      setSaveOpen(false);
      setNote(group ? `Saved, and "${name}" is now one of your groups in every country picker.` : `Saved as "${name}".`);
      loadSide();
    } catch (e) {
      setNote(String((e as Error).message || e));
    }
  };

  const openSaved = async (q: SavedQuery) => {
    setText(q.text);
    setSavedId(q.id);
    setReading(null);
    setHelp(false);
    try {
      const got = await queryApi.look(q.id);
      ran.current = JSON.stringify(q.spec);
      setSpec(q.spec);
      setResult(got);
      loadSide();
    } catch (e) {
      setError(String((e as Error).message || e));
    }
  };

  const csv = async () => {
    try {
      saveText(await queryApi.csv(spec), fileName("query", result?.title || "results") + ".csv");
    } catch (e) {
      setError(String((e as Error).message || e));
    }
  };

  // Countries go to Explore as a table with the query's figures, beside a map of the first one.
  const exploreHref = useMemo(() => {
    if (!result || result.spec.list !== "countries" || result.spec.group.length) return null;
    const inds = result.spec.show.concat(result.spec.where.flatMap((c) => (isCond(c) ? [c.field] : c.any.map((x) => x.field))))
      .filter((f) => f.f.startsWith("ind:")).map((f) => f.f.slice(4));
    const uniq = [...new Set(inds)];
    if (!uniq.length) return null;
    const sel = result.rows.map((r) => r._entity).filter((x): x is string => !!x).slice(0, 8);
    const base = DEFAULT_WORKSPACE.panels[0];
    return "/?" + toQuery({ ...DEFAULT_WORKSPACE, layout: "2h", selection: sel,
      panels: [{ ...base, id: "p0", view: "table", indicator: uniq[0], cols: uniq.slice(1, 6) }, { ...base, id: "p1", view: "map", indicator: uniq[0] }] });
  }, [result]);

  const keep = async () => {
    if (!result) return;
    try {
      await api.addHighlight({ kind: "table", title: result.title, text, page_url: queryHref(spec, text), page_title: "Query",
        entities: result.rows.map((r) => r._entity).filter((x): x is string => !!x).slice(0, 40), sources: result.sources.join("; "),
        table: { columns: result.columns.map((c) => c.label + (c.unit ? ` (${c.unit})` : "")),
          rows: result.rows.slice(0, 200).map((r) => result.columns.map((c) => (typeof r[c.key] === "number" ? (r[c.key] as number) : cellText(c, r[c.key])))) } });
      setNote("Kept in Highlights (first 200 rows).");
    } catch (e) {
      setNote(String((e as Error).message || e));
    }
  };

  const firstNum = result?.columns.find((c) => c.kind === "num")?.key;

  return (
    <Grid className="query-page">
      <div className="title-row">
        <h1>Query</h1>
        <div className="chips-row">
          <button className="link small" onClick={() => setHelp(!help)}>{help ? "Hide help" : "Help and examples"}</button>
          <Link className="small" href="/settings#query">Settings</Link>
        </div>
      </div>

      <div className="query-layout">
      <div className="grid query-main">
      <div className="card">
        <form className="query-box" onSubmit={(e) => { e.preventDefault(); read(text); }}>
          <input type="search" value={text} onChange={(e) => setText(e.target.value)} autoFocus
            placeholder="Ask in plain words: power stations in NZ and Australia above 100 MW" aria-label="Your question" />
          <button className="primary" type="submit" disabled={busy || !text.trim()}>{busy ? "Working…" : "Read it"}</button>
          <button type="button" onClick={back} disabled={!undo.length} title="Undo the last change">Undo</button>
          <button type="button" onClick={forward} disabled={!redo.length} title="Redo">Redo</button>
          <button type="button" onClick={() => { setText(""); setReading(null); setResult(null); setSavedId(null); setSpec(EMPTY); }}>Start again</button>
        </form>
        {reading && (
          <div className="query-reading">
            <div className="chips-row">
              <span className="ink-3 small">Read as</span>
              {reading.read.map((r, i) => (
                <span key={i} className={`chip query-read ${r.kind}`} title={r.kind}>
                  <b>{r.text}</b> → {r.as}
                </span>
              ))}
            </div>
            {reading.unused.length > 0 && <p className="small warn-text">Not used: {reading.unused.join(", ")}. Add them with the chips below if they matter.</p>}
            {Object.entries(reading.alternatives).map(([word, alts]) => {
              const now = alts[0];
              return alts.length > 1 && (
                <p key={word} className="small">
                  “{word}” could also mean{" "}
                  {alts.slice(1, 6).map((a, i) => (
                    <span key={a.id}>{i > 0 && ", "}<button className="link" onClick={() => swapIndicator(now.id, a.id)}>{a.name}</button></span>
                  ))}.
                </p>
              );
            })}
            {reading.ai && <p className="small ink-3">The local AI placed the words marked “figure (AI)”. Check them.</p>}
          </div>
        )}
      </div>

      {help && (
        <div className="card query-help">
          <h3>What you can ask</h3>
          <p className="small ink-2">Type a question, then change any chip below. The query reads only from the data you have: countries,
            map items (power stations, ports, hospitals…), cities and regions. Nothing you type runs as code.</p>
          <ul className="query-examples">
            {EXAMPLES.map(([q, why]) => (
              <li key={q}><button className="link" onClick={() => { setText(q); read(q); }}>{q}</button> <span className="ink-3 small">{why}</span></li>
            ))}
          </ul>
          <p className="small ink-3">Words that work: above, below, at least, between, top 10, top 10%, bottom, not, or, within 50 km of,
            near, by country, by fuel, total, how many, per million people, in 2010, over 10 years, G7 average, than Australia,
            NZ dollars, today&apos;s prices, former countries. Draw an area on the Map tab to limit any query to it.</p>
        </div>
      )}

      {error && <p className="error">{error}</p>}

      <div className="card query-builder">
        <Row label="List">
          <select value={spec.list} onChange={(e) => setSpec((s) => ({ ...s, list: e.target.value, group: [], show: [], where: [], sort: null }))}>
            <option value="countries">Countries</option>
            {options?.has_cities && <option value="cities">Cities</option>}
            {options?.has_regions && <option value="regions">Regions inside countries</option>}
            <option value="years">Years (for the places in “In”)</option>
            {!!options?.events.kinds.length && <option value="events">Events (elections, leaders, wars…)</option>}
            <optgroup label="Map items">
              {options?.layers.filter((l) => l.count > 0).map((l) => <option key={l.id} value={`layer:${l.id}`}>{l.many[0].toUpperCase() + l.many.slice(1)} ({l.count.toLocaleString()})</option>)}
            </optgroup>
          </select>
          {spec.list === "countries" && (
            <label className="small"><input type="checkbox" checked={!!spec.former} onChange={(e) => setSpec((s) => ({ ...s, former: e.target.checked }))} /> include former countries</label>
          )}
          {layer?.as_of && <span className="small warn-text">This list was last updated in {dayText(layer.as_of)}.</span>}
          {spec.list === "years" && !spec.in.length && <span className="small warn-text">Pick a place in “In” (up to 12).</span>}
        </Row>
        {timeList && (
          <Row label="Years">
            <label className="small">from <input type="number" className="query-num-input" min={1000} max={2200} value={spec.span?.from ?? ""}
              onChange={(e) => setSpec((s) => ({ ...s, span: { from: e.target.value ? Number(e.target.value) : null, to: s.span?.to ?? null } }))} /></label>
            <label className="small">to <input type="number" className="query-num-input" min={1000} max={2200} value={spec.span?.to ?? ""}
              onChange={(e) => setSpec((s) => ({ ...s, span: { from: s.span?.from ?? null, to: e.target.value ? Number(e.target.value) : null } }))} /></label>
            {spec.span && <button className="link small" onClick={() => setSpec((s) => ({ ...s, span: null }))}>All years</button>}
          </Row>
        )}
        <Row label="In">
          <div className="query-places"><PlacePicker value={places(spec.in)} onChange={(p) => setSpec((s) => ({ ...s, in: p.map((x) => x.id) }))} placeholder="Anywhere" /></div>
        </Row>
        <Row label="Not in">
          <div className="query-places"><PlacePicker value={places(spec.not_in)} onChange={(p) => setSpec((s) => ({ ...s, not_in: p.map((x) => x.id) }))} placeholder="Nowhere left out" /></div>
        </Row>
        {!timeList && <Row label="Area">
          {spec.area ? (
            <span className="chip">{areaText(spec.area)} <button onClick={() => setSpec((s) => ({ ...s, area: null }))} aria-label="Remove area">×</button></span>
          ) : <span className="ink-3 small">None.</span>}
          <button className="link small" onClick={() => setTab("map")}>Draw on the map</button>
          {!!options?.areas.length && (
            <select value="" onChange={(e) => { const a = options.areas.find((x) => x.id === e.target.value); if (a) setSpec((s) => ({ ...s, area: { ...a.area, label: a.name } })); }}>
              <option value="">My areas…</option>
              {options.areas.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          )}
          {spec.area && !spec.area.label && (
            <button className="link small" onClick={async () => {
              const name = window.prompt("Name this area");
              if (!name || !spec.area) return;
              try {
                await queryApi.saveArea(name, spec.area);
                setSpec((s) => ({ ...s, area: s.area ? { ...s.area, label: name } : s.area }));
                queryApi.options().then(setOptions).catch(() => {});
              } catch (e) { setNote(String((e as Error).message || e)); }
            }}>Keep this area</button>
          )}
        </Row>}
        <Row label="Where">
          {spec.where.map((c, i) => (
            <span key={i} className={`chip query-cond${editing === `w${i}` ? " on" : ""}`}>
              {isCond(c)
                ? <button className="link" onClick={() => setEditing(editing === `w${i}` ? null : `w${i}`)}>{condText(c)}</button>
                : <span>any of: {c.any.map(condText).join(" or ")}</span>}
              <button onClick={() => { setEditing(null); setSpec((s) => ({ ...s, where: s.where.filter((_, j) => j !== i) })); }} aria-label="Remove">×</button>
            </span>
          ))}
          <button className="link small" onClick={() => {
            const f: Field = layer?.size ? { f: "size" } : { f: `ind:${["countries", "years", "events"].includes(spec.list) ? "pop_total" : ""}` };
            setSpec((s) => ({ ...s, where: [...s.where, { field: f.f === "ind:" ? { f: "population" } : f, op: ">", value: 0 }] }));
            setEditing(`w${spec.where.length}`);
          }}>+ condition</button>
        </Row>
        {editing?.startsWith("w") && (() => {
          const i = Number(editing.slice(1));
          const c = spec.where[i];
          if (!c || !isCond(c)) return null;
          return <CondEditor cond={c} spec={spec} options={options} indicators={indicators} entities={entities}
            onChange={(n) => setSpec((s) => ({ ...s, where: s.where.map((x, j) => (j === i ? n : x)) }))}
            onOr={() => setSpec((s) => ({ ...s, where: s.where.map((x, j) => (j === i ? { any: [c, { ...c }] } : x)) }))}
            onClose={() => setEditing(null)} />;
        })()}
        {!timeList && <Row label="Near">
          {spec.near ? (
            <span className="chip">within {spec.near.km} km of a {options?.layers.find((l) => l.id === spec.near!.layer)?.one ?? spec.near.layer}
              {spec.near.category.length ? ` (${spec.near.category.join(" or ")})` : ""}
              <button onClick={() => setSpec((s) => ({ ...s, near: null }))} aria-label="Remove">×</button></span>
          ) : <span className="ink-3 small">Not used.</span>}
          <NearEditor options={options} value={spec.near ?? null} onChange={(n) => setSpec((s) => ({ ...s, near: n }))} />
        </Row>}
        <Row label="Group by">
          {spec.group.map((g) => (
            <span key={g} className="chip">{g === "category" ? layer?.category ?? "Kind" : GROUPS.find((x) => x[0] === g)?.[1] ?? fieldLabel({ f: g })}
              <button onClick={() => setSpec((s) => ({ ...s, group: s.group.filter((x) => x !== g) }))} aria-label="Remove">×</button></span>
          ))}
          <select value="" onChange={(e) => e.target.value && setSpec((s) => ({ ...s, group: [...s.group, e.target.value], totals: s.totals.length ? s.totals : ["count"] }))}>
            <option value="">+ group…</option>
            {GROUPS.filter(([g]) => !spec.group.includes(g) && (g !== "category" || layer?.category) && (g !== "country" || spec.list !== "countries"))
              .map(([g, l]) => <option key={g} value={g}>{g === "category" ? layer?.category ?? l : l}</option>)}
            {layer?.fields.filter((f) => !spec.group.includes(`prop:${f.key}`)).map((f) => <option key={f.key} value={`prop:${f.key}`}>{f.label}</option>)}
          </select>
          {spec.group.length > 0 && <TotalsEditor spec={spec} layerSize={layer?.size?.label ?? null} fieldLabel={fieldLabel}
            onChange={(totals) => setSpec((s) => ({ ...s, totals }))} />}
        </Row>
        <Row label="Show">
          {spec.show.map((f, i) => (
            <span key={keyOf(f) + i} className="chip">{fieldLabel(f)}
              <select className="query-year" value={f.year || "latest"} title="Which year"
                onChange={(e) => setSpec((s) => ({ ...s, show: s.show.map((x, j) => (j === i ? { ...x, year: e.target.value } : x)) }))}>
                {YEAR_MODES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                {f.year?.startsWith("y:") && <option value={f.year}>In {f.year.slice(2)}</option>}
              </select>
              <button onClick={() => setSpec((s) => ({ ...s, show: s.show.filter((_, j) => j !== i) }))} aria-label="Remove">×</button></span>
          ))}
          {spec.list !== "cities" && (
            <IndicatorSelect indicators={indicators} value="" label="" placeholder="+ figure…"
              onChange={(id) => id && setSpec((s) => ({ ...s, show: [...s.show, { f: `ind:${id}` }] }))} />
          )}
          {spec.list === "cities" && (
            <select value="" onChange={(e) => e.target.value && setSpec((s) => ({ ...s, show: [...s.show, { f: `city:${e.target.value}` }] }))}>
              <option value="">+ city figure…</option>
              {options?.city_figures.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          )}
          {layer && layer.fields.length > 0 && (
            <select value="" onChange={(e) => e.target.value && setSpec((s) => ({ ...s, show: [...s.show, { f: `prop:${e.target.value}` }] }))}>
              <option value="">+ column…</option>
              {layer.fields.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
            </select>
          )}
        </Row>
        <Row label="Worked out">
          {spec.worked.map((w, i) => (
            <span key={i} className="chip">{w.name}
              <button onClick={() => setSpec((s) => ({ ...s, worked: s.worked.filter((_, j) => j !== i) }))} aria-label="Remove">×</button></span>
          ))}
          <WorkedEditor result={result} onAdd={(w) => setSpec((s) => ({ ...s, worked: [...s.worked, w] }))} />
        </Row>
        <Row label="Sort">
          <select value={spec.sort?.by ?? ""} onChange={(e) => setSpec((s) => ({ ...s, sort: e.target.value ? { by: e.target.value, desc: s.sort?.desc ?? true } : null }))}>
            <option value="">As it comes</option>
            {result?.columns.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
          </select>
          {spec.sort && (
            <button className="link small" onClick={() => setSpec((s) => ({ ...s, sort: s.sort ? { ...s.sort, desc: !s.sort.desc } : null }))}>
              {spec.sort.desc ? "Biggest first" : "Smallest first"}</button>
          )}
          <span className="ink-3 small">Money in</span>
          <select value={spec.money.currency} onChange={(e) => setSpec((s) => ({ ...s, money: { ...s.money, currency: e.target.value as "USD" | "NZD" } }))}>
            <option value="USD">US$</option><option value="NZD">NZ$</option>
          </select>
          <select value={spec.money.prices} onChange={(e) => setSpec((s) => ({ ...s, money: { ...s.money, prices: e.target.value as "each" | "today" } }))}>
            <option value="each">each year&apos;s prices</option><option value="today">today&apos;s prices</option>
          </select>
        </Row>
      </div>

      {result && (
        <div className="card query-result">
          <div className="title-row">
            <div>
              <h2>{result.title}</h2>
              <p className="small ink-2">
                {result.total.toLocaleString()} {result.total === 1 ? result.what.one : result.what.many}
                {result.shown < result.total && ` (showing the first ${result.shown.toLocaleString()}; the CSV has them all)`}
                {busy && " · updating…"}
              </p>
            </div>
            <div className="chips-row query-actions">
              <button onClick={csv}>CSV</button>
              <button onClick={() => setSaveOpen(!saveOpen)}>{savedId ? "Save changes" : "Save"}</button>
              {exploreHref && <Link className="button" href={exploreHref}>Open in Explore</Link>}
              <Link className="button" href={queryHref(spec, text, "/query/table")}>Full table</Link>
              <button onClick={keep}>Keep in Highlights</button>
              <button onClick={() => { navigator.clipboard?.writeText(location.origin + queryHref(spec, text)); setNote("Link copied."); }}>Copy link</button>
              <AskButton title={result.title} className="button" parts={() => [
                { key: "query", kind: "page", label: "The query", text: `${result.title}. ${text}` },
                { key: "rows", kind: "data", label: `${Math.min(60, result.rows.length)} rows`,
                  text: [result.columns.map((c) => c.label + (c.unit ? ` (${c.unit})` : "")).join(" | "),
                    ...result.rows.slice(0, 60).map((r) => result.columns.map((c) => cellText(c, r[c.key])).join(" | "))].join("\n") },
                ...(result.notes.length ? [{ key: "notes", kind: "notes" as const, label: "Notes", text: result.notes.join("\n") }] : []),
              ]} />
            </div>
          </div>
          {saveOpen && <SaveBox initial={saved.find((q) => q.id === savedId)?.name || result.title} countries={result.spec.list === "countries" && !result.spec.group.length}
            onSave={doSave} onCancel={() => setSaveOpen(false)} />}
          {note && <p className="small ok-text">{note} <button className="link small" onClick={() => setNote(null)}>OK</button></p>}
          {result.change && !result.change.first && (result.change.added.length > 0 || result.change.removed.length > 0) && (
            <p className="small">Since you last looked: {result.change.added.length > 0 && <>new <b>{result.change.added.join(", ")}</b>. </>}
              {result.change.removed.length > 0 && <>gone <b>{result.change.removed.map((x) => names[x] || x).join(", ")}</b>.</>}</p>
          )}
          {result.notes.map((n) => <p key={n} className="small warn-text">{n}</p>)}
          <div className="seg" role="group" aria-label="Show as" style={{ marginBottom: 8 }}>
            {(["table", "chart", "map"] as Tab[]).filter((t) => t !== "map" || !timeList).map((t) => (
              <button key={t} className={tab === t ? "on" : ""} aria-pressed={tab === t} onClick={() => setTab(t)}>
                {t === "table" ? "Table" : t === "chart" ? "Chart" : "Map"}</button>
            ))}
          </div>
          {tab === "table" && <ResultTable result={result} />}
          {tab === "chart" && <ResultChart result={result} />}
          {tab === "map" && !timeList && (
            <>
              <p className="small ink-3">Draw a circle, box or shape to limit the query to that area. Dots are the results{firstNum ? ", sized by the first figure" : ""}.</p>
              <AreaMap area={spec.area} onArea={(a) => setSpec((s) => ({ ...s, area: a }))} rows={result.rows} valueKey={firstNum} height={460} />
              <InsideCard area={spec.area ?? null} />
            </>
          )}
          {result.missing.count > 0 && (
            <details className="small">
              <summary>{result.missing.count.toLocaleString()} left out for having no figure</summary>
              <p className="ink-2">{result.missing.names.join(", ")}{result.missing.count > result.missing.names.length ? "…" : ""}</p>
            </details>
          )}
          {result.sources.length > 0 && <p className="caption">Sources: {result.sources.join("; ")}</p>}
        </div>
      )}
      {!result && tab === "map" && (
        <><div className="card"><AreaMap area={spec.area} onArea={(a) => setSpec((s) => ({ ...s, area: a }))} rows={[]} height={420} /></div>
          <InsideCard area={spec.area ?? null} /></>
      )}
      {!result && !help && !busy && (
        <p className="ink-3">Type a question above, or <button className="link" onClick={() => setHelp(true)}>see some examples</button>.</p>
      )}

      </div>
      <div className="query-side">
        <div className="card">
          <h3>Saved queries</h3>
          {!saved.length && <p className="small ink-3">None yet. Save a query to come back to it and see what changed.</p>}
          <ul className="query-list">
            {saved.map((q) => {
              const c = changes[q.id];
              return (
                <li key={q.id}>
                  <button className="link" onClick={() => openSaved(q)}>{q.name}</button>
                  {q.group && <span className="chip small" title="Shows in country pickers">{q.group.live ? "live group" : "fixed group"}</span>}
                  <button className={`link small${q.alert ? " query-alert-on" : ""}`} aria-pressed={!!q.alert}
                    title={q.alert ? "The Briefing tells you when its rows change. Click to stop." : "Tell me on the Briefing when its rows change"}
                    onClick={async () => { try { await queryApi.alert(q.id, !q.alert); loadSide(); } catch (e) { setNote(String((e as Error).message || e)); } }}>
                    {q.alert ? "Alert on" : "Alert off"}</button>
                  {c?.error && <span className="small error"> {c.error}</span>}
                  {c && !c.error && <span className="small ink-3"> {c.rows?.toLocaleString()} {c.what}</span>}
                  {c && (c.added || c.removed) ? <span className="small warn-text"> +{c.added ?? 0} / −{c.removed ?? 0} since you looked</span> : null}
                  <button className="link small" onClick={async () => { if (!window.confirm(`Delete "${q.name}"?`)) return; await queryApi.drop(q.id); if (savedId === q.id) setSavedId(null); loadSide(); }}>Delete</button>
                </li>
              );
            })}
          </ul>
        </div>
        <div className="card">
          <h3>Recent queries</h3>
          {!history.length && <p className="small ink-3">The last 50 queries you run show here.</p>}
          <ul className="query-list">
            {history.slice(0, 12).map((h) => (
              <li key={h.hash + h.at}>
                <button className="link" onClick={() => { setText(h.text); setReading(null); setSavedId(null); setSpec(h.spec); }}>{h.title || h.text}</button>
                <span className="small ink-3"> {h.rows.toLocaleString()} rows · {timeText(h.at)}</span>
              </li>
            ))}
          </ul>
        </div>
        {!!options?.areas.length && (
          <div className="card">
            <h3>My areas</h3>
            <ul className="query-list">
              {options.areas.map((a) => (
                <li key={a.id}>
                  <button className="link" onClick={() => setSpec((s) => ({ ...s, area: { ...a.area, label: a.name } }))}>{a.name}</button>
                  <button className="link small" onClick={async () => { await queryApi.dropArea(a.id); queryApi.options().then(setOptions).catch(() => {}); }}>Delete</button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      </div>
    </Grid>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="query-row"><span className="query-row-label">{label}</span><div className="chips-row">{children}</div></div>;
}

// Change one condition: which figure, which year, the test and the number (or another country, or a group average).
function CondEditor({ cond, spec, options, indicators, entities, onChange, onOr, onClose }: {
  cond: Cond; spec: Spec; options: Options | null; indicators: Indicator[]; entities: Entity[];
  onChange: (c: Cond) => void; onOr: () => void; onClose: () => void;
}) {
  const layer = listLayer(options, spec.list);
  const f = cond.field;
  const fixed: [string, string][] = [
    ...(layer?.size ? [["size", layer.size.label] as [string, string]] : []),
    ...(layer?.category ? [["category", layer.category] as [string, string]] : []),
    ...(layer?.fields.map((x) => [`prop:${x.key}`, x.label] as [string, string]) ?? []),
    ...(spec.list === "cities" ? [["population", "People"] as [string, string], ...(options?.city_figures.map((c) => [`city:${c.id}`, c.name] as [string, string]) ?? [])] : []),
    ...(spec.area?.kind === "circle" ? [["distance", "Distance from the centre"] as [string, string]] : []),
    ...(spec.list === "years" || spec.list === "events" ? [["year", "Year"] as [string, string]] : []),
    ...(spec.list === "years" ? (options?.events.kinds.map((k) => [`event:${k.id}`, `Events going on: ${k.label.toLowerCase()}`] as [string, string]) ?? []) : []),
  ];
  const groups = entities.filter((e) => e.type !== "country" && e.type !== "historical_country");
  const vsKind = cond.vs?.entity ? "entity" : cond.vs?.avg ? "avg" : cond.vs?.median ? "median" : "number";
  const yearMode = f.year?.startsWith("y:") ? "year" : f.year || "latest";
  return (
    <div className="query-editor">
      <label className="small">Figure{" "}
        <select value={f.f.startsWith("ind:") ? "ind" : f.f} onChange={(e) => onChange({ ...cond, field: { f: e.target.value === "ind" ? "ind:pop_total" : e.target.value } })}>
          {spec.list !== "cities" && <option value="ind">A country figure…</option>}
          {fixed.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      {f.f.startsWith("ind:") && (
        <IndicatorSelect indicators={indicators} value={f.f.slice(4)} label="" onChange={(id) => onChange({ ...cond, field: { ...f, f: `ind:${id}` } })} />
      )}
      {(f.f.startsWith("ind:") || f.f.startsWith("city:")) && (
        <label className="small">Year{" "}
          <select value={yearMode} onChange={(e) => onChange({ ...cond, field: { ...f, year: e.target.value === "year" ? `y:${new Date().getFullYear() - 2}` : e.target.value } })}>
            {YEAR_MODES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            <option value="year">In one year…</option>
          </select>
          {yearMode === "year" && <input type="number" className="query-num-input" value={f.year!.slice(2)} min={1800} max={2100}
            onChange={(e) => onChange({ ...cond, field: { ...f, year: `y:${e.target.value}` } })} />}
        </label>
      )}
      <label className="small"><input type="checkbox" checked={!!cond.not} onChange={(e) => onChange({ ...cond, not: e.target.checked })} /> not</label>
      <select value={cond.op} onChange={(e) => {
        const op = e.target.value as Op;
        const value = op === "in" || op === "has" ? (Array.isArray(cond.value) ? cond.value : []) : op === "top" || op === "bottom" ? 10 : op.endsWith("_pct") ? 10 : typeof cond.value === "number" ? cond.value : 0;
        onChange({ ...cond, op, value, vs: op.startsWith("top") || op.startsWith("bottom") || op === "known" || op === "in" || op === "has" ? undefined : cond.vs });
      }}>
        {OPS.map((o) => <option key={o} value={o}>{OP_LABEL[o]}</option>)}
      </select>
      {(cond.op === "in" || cond.op === "has") ? (
        cond.field.f === "category" && layer?.categories.length ? (
          <select multiple size={Math.min(6, layer.categories.length)} value={Array.isArray(cond.value) ? cond.value : []}
            onChange={(e) => onChange({ ...cond, value: [...e.target.selectedOptions].map((o) => o.value) })}>
            {layer.categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        ) : <input value={Array.isArray(cond.value) ? cond.value.join(", ") : String(cond.value ?? "")} placeholder="words, separated by commas"
          onChange={(e) => onChange({ ...cond, value: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} />
      ) : cond.op !== "known" && (
        <>
          {[">", ">=", "<", "<=", "=", "!="].includes(cond.op) && (
            <select value={vsKind} onChange={(e) => {
              const k = e.target.value;
              onChange({ ...cond, vs: k === "number" ? undefined : k === "entity" ? { entity: "AUS" } : k === "avg" ? { avg: "WLD" } : { median: "WLD" } });
            }}>
              <option value="number">a number</option>
              {f.f.startsWith("ind:") && <><option value="entity">a country</option><option value="avg">a group&apos;s average</option><option value="median">a group&apos;s median</option></>}
            </select>
          )}
          {vsKind === "number" || !cond.vs ? (
            <input type="number" className="query-num-input" value={typeof cond.value === "number" ? cond.value : ""} step="any"
              onChange={(e) => onChange({ ...cond, value: e.target.value === "" ? undefined : Number(e.target.value) })} />
          ) : vsKind === "entity" ? (
            <select value={cond.vs.entity} onChange={(e) => onChange({ ...cond, vs: { ...cond.vs, entity: e.target.value } })}>
              {entities.filter((e) => e.type === "country").map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name}</option>)}
            </select>
          ) : (
            <select value={cond.vs.avg ?? cond.vs.median} onChange={(e) => onChange({ ...cond, vs: vsKind === "avg" ? { avg: e.target.value, times: cond.vs?.times } : { median: e.target.value, times: cond.vs?.times } })}>
              <option value="WLD">All countries</option>
              {groups.map((e) => <option key={e.entity_id} value={e.entity_id}>{e.short_name || e.name}</option>)}
            </select>
          )}
          {cond.vs && (
            <label className="small">× <input type="number" className="query-num-input" step="any" value={cond.vs.times ?? 1}
              onChange={(e) => onChange({ ...cond, vs: { ...cond.vs, times: Number(e.target.value) || 1 } })} /></label>
          )}
          {cond.op === "between" && (
            <>and <input type="number" className="query-num-input" step="any" value={cond.value2 ?? ""} onChange={(e) => onChange({ ...cond, value2: Number(e.target.value) })} /></>
          )}
        </>
      )}
      <button className="link small" onClick={onOr} title="Make this an either/or test">or…</button>
      <button className="small" onClick={onClose}>Done</button>
    </div>
  );
}

// What each group adds up: how many, and the total, average, median, smallest or biggest of a figure.
function TotalsEditor({ spec, layerSize, fieldLabel, onChange }: {
  spec: Spec; layerSize: string | null; fieldLabel: (f: Field) => string; onChange: (t: string[]) => void;
}) {
  const [how, setHow] = useState("sum");
  const fields = [...(layerSize ? [{ key: "size", label: layerSize }] : []),
    ...spec.show.map((f) => ({ key: keyOf(f), label: fieldLabel(f) }))];
  const [field, setField] = useState("");
  const label = (t: string) => {
    if (t === "count") return "Count";
    const [h, f] = [t.slice(0, t.indexOf(":")), t.slice(t.indexOf(":") + 1)];
    return `${TOTAL_LABEL[h] ?? h} ${(fields.find((x) => x.key === f)?.label ?? f).toLowerCase()}`;
  };
  const pick = field || fields[0]?.key || "";
  return (
    <>
      {spec.totals.map((t) => (
        <span key={t} className="chip">{label(t)}
          <button onClick={() => onChange(spec.totals.filter((x) => x !== t))} aria-label="Remove">×</button></span>
      ))}
      {!spec.totals.includes("count") && <button className="link small" onClick={() => onChange(["count", ...spec.totals])}>+ count</button>}
      {fields.length > 0 && (
        <span className="query-inline">
          <select value={how} onChange={(e) => setHow(e.target.value)} aria-label="Which total">
            {TOTALS.filter((t) => t !== "count").map((t) => <option key={t} value={t}>{TOTAL_LABEL[t]}</option>)}
          </select>
          <select value={pick} onChange={(e) => setField(e.target.value)} aria-label="Of which figure">
            {fields.map((f) => <option key={f.key} value={f.key}>{f.label}</option>)}
          </select>
          <button className="small" disabled={!pick || spec.totals.includes(`${how}:${pick}`)}
            onClick={() => onChange([...spec.totals, `${how}:${pick}`])}>Add</button>
        </span>
      )}
    </>
  );
}

function NearEditor({ options, value, onChange }: { options: Options | null; value: Spec["near"] | null; onChange: (n: Spec["near"] | null) => void }) {
  const [open, setOpen] = useState(false);
  const [layer, setLayer] = useState(value?.layer ?? "");
  const [km, setKm] = useState(value?.km ?? 20);
  const [cats, setCats] = useState<string[]>(value?.category ?? []);
  const lo = options?.layers.find((l) => l.id === layer);
  if (!open) return <button className="link small" onClick={() => setOpen(true)}>{value ? "Change" : "+ near another kind of place"}</button>;
  return (
    <span className="query-editor">
      within <input type="number" className="query-num-input" min={0.1} max={2000} value={km} onChange={(e) => setKm(Number(e.target.value))} /> km of a
      <select value={layer} onChange={(e) => { setLayer(e.target.value); setCats([]); }}>
        <option value="">choose…</option>
        {options?.layers.filter((l) => l.kind === "stored" && l.count > 0).map((l) => <option key={l.id} value={l.id}>{l.one}</option>)}
      </select>
      {lo && lo.categories.length > 0 && (
        <select multiple size={Math.min(5, lo.categories.length)} value={cats} onChange={(e) => setCats([...e.target.selectedOptions].map((o) => o.value))}>
          {lo.categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      )}
      <button className="small" disabled={!layer} onClick={() => { onChange({ layer, km, category: cats }); setOpen(false); }}>Use</button>
      <button className="link small" onClick={() => setOpen(false)}>Cancel</button>
    </span>
  );
}

// A figure worked out from two columns: A ÷ B × scale (per person, per km², share…).
function WorkedEditor({ result, onAdd }: { result: Result | null; onAdd: (w: { name: string; a: string; b: string; scale: number }) => void }) {
  const [open, setOpen] = useState(false);
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [scale, setScale] = useState(1);
  const [name, setName] = useState("");
  const nums = result?.columns.filter((c) => c.kind === "num" && !c.key.startsWith("w:")) ?? [];
  if (!open) return <button className="link small" onClick={() => setOpen(true)} disabled={nums.length < 2} title={nums.length < 2 ? "Show two figures first" : ""}>+ worked-out figure</button>;
  const label = (k: string) => nums.find((c) => c.key === k)?.label ?? k;
  return (
    <span className="query-editor">
      <select value={a} onChange={(e) => setA(e.target.value)}><option value="">choose…</option>{nums.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}</select>
      ÷
      <select value={b} onChange={(e) => setB(e.target.value)}><option value="">choose…</option>{nums.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}</select>
      ×
      <select value={scale} onChange={(e) => setScale(Number(e.target.value))}>
        {[1, 100, 1000, 1e6].map((s) => <option key={s} value={s}>{s === 1e6 ? "1 million" : s.toLocaleString()}</option>)}
      </select>
      <input value={name} placeholder="name" onChange={(e) => setName(e.target.value)} />
      <button className="small" disabled={!a || !b} onClick={() => {
        onAdd({ name: name.trim() || `${label(a)} per ${scale === 1 ? "" : scale === 1e6 ? "million " : scale.toLocaleString() + " "}${label(b)}`.slice(0, 60), a, b, scale });
        setOpen(false); setA(""); setB(""); setName("");
      }}>Add</button>
      <button className="link small" onClick={() => setOpen(false)}>Cancel</button>
    </span>
  );
}

function SaveBox({ initial, countries, onSave, onCancel }: {
  initial: string; countries: boolean; onSave: (name: string, group: null | { live: boolean }) => void; onCancel: () => void;
}) {
  const [name, setName] = useState(initial);
  const [group, setGroup] = useState<"" | "live" | "fixed">("");
  return (
    <div className="query-editor">
      <input value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" />
      {countries && (
        <select value={group} onChange={(e) => setGroup(e.target.value as "" | "live" | "fixed")} title="A group shows in every country picker">
          <option value="">Just the query</option>
          <option value="live">Also as a group that follows the query</option>
          <option value="fixed">Also as a group of today&apos;s countries</option>
        </select>
      )}
      <button className="primary small" disabled={!name.trim()} onClick={() => onSave(name.trim(), group ? { live: group === "live" } : null)}>Save</button>
      <button className="link small" onClick={onCancel}>Cancel</button>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="ink-3">Loading…</p>}><QueryPage /></Suspense>;
}
