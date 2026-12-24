"use client";

import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Grid from "@/components/Grid";
import ResearchNote from "@/components/ResearchNote";
import { openAsk } from "@/lib/ai";
import { api, type RelLinksMeta, type RelScan, type RelScanRow } from "@/lib/api";
import { useEntityNames } from "@/lib/flags";
import { FactorChips, type LinksState } from "@/components/religion/ReligionLinks";

// Religion > Lines up with: one religion measure against every switched-on figure (rates, shares and per-person
// values), each before and after income, temperature and region (or the ticked factors), grouped by area. A row opens
// the Links tab for that pair. Worked out by the API once per build (religion_scan.py).

type Show = "hold" | "all" | "goes" | "chance" | "few" | "unclear";
const SHOW: [Show, string][] = [["hold", "Links that hold up"], ["goes", "Links that go away"], ["few", "Rest on a few countries"], ["unclear", "Too uncertain to call"],
  ["chance", "May be chance"], ["all", "All figures"]];
const STATUS: Record<string, string> = { holds: "holds", appears: "appears after", flips: "turns round", goes: "goes away", unclear: "too uncertain",
  few: "rests on a few", chance: "may be chance", none: "none" };
const sign = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(d)}`);
const pos = (v: number) => `${50 + Math.max(-1, Math.min(1, v)) * 50}%`;

function Bar({ r }: { r: RelScanRow }) {
  const b = r.after ?? 0;
  const faint = !["holds", "appears", "flips"].includes(r.status);
  return (
    <div style={{ position: "relative", height: 18, background: "var(--surface-2)", borderRadius: 4, minWidth: 160 }}>
      <span style={{ position: "absolute", left: "50%", top: -3, bottom: -3, borderLeft: "1px solid var(--ink-2)" }} />
      <span style={{ position: "absolute", top: 3, bottom: 3, left: b < 0 ? pos(b) : "50%", width: `${Math.min(1, Math.abs(b)) * 50}%`,
        background: b < 0 ? "var(--series-1)" : "var(--series-2)", borderRadius: 3, opacity: faint ? 0.4 : 1 }} />
      {r.lo !== null && r.hi !== null && <span style={{ position: "absolute", top: 8, height: 2, background: "var(--ink-2)", left: pos(r.lo),
        width: `calc(${pos(r.hi)} - ${pos(r.lo)})` }} />}
      {r.raw !== null && <span title={`before: ${sign(r.raw)}`} style={{ position: "absolute", top: -2, bottom: -2, left: pos(r.raw), borderLeft: "3px solid var(--ink-2)", opacity: 0.7 }} />}
    </div>
  );
}

export default function ReligionScan({ state, set, openLinks }: {
  state: LinksState; set: (s: Partial<LinksState>) => void; openLinks: (outcome: string, lo: number, hi: number) => void;
}) {
  const nameOf = useEntityNames();
  const [meta, setMeta] = useState<RelLinksMeta | null>(null);
  const [d, setD] = useState<RelScan | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [area, setArea] = useState("");
  const [show, setShow] = useState<Show>("hold");
  const [find, setFind] = useState("");
  const [years, setYears] = useState<{ lo?: number; hi?: number }>({});
  const [all, setAll] = useState(false);
  const account = state.account.join(",");
  useEffect(() => { api.religionLinksMeta().then(setMeta).catch((e) => setErr(String(e.message || e))); }, []);
  useEffect(() => {
    let live = true;
    setD(null);
    api.religionScan(state.measure, account, years.lo, years.hi)
      .then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [state.measure, account, years.lo, years.hi]);
  const rows = useMemo(() => {
    if (!d) return [];
    const f = find.trim().toLowerCase();
    return d.rows.filter((r) => (!area || r.area === area) && (!f || r.name.toLowerCase().includes(f) || r.id.includes(f)) &&
      (show === "all" || (show === "hold" ? ["holds", "appears", "flips"].includes(r.status) : r.status === show)));
  }, [d, area, show, find]);
  if (err && !d) return <p className="error">{err}</p>;
  if (!meta) return <p className="muted">Loading…</p>;
  const toggle = (f: string) => set({ account: state.account.includes(f) ? state.account.filter((x) => x !== f) : [...state.account, f] });
  const factorWords = d ? (d.factors.map((f) => f.name.toLowerCase()).join(", ") || "nothing") : "";
  const counts = d?.counts ?? {};
  const held = (counts.holds ?? 0) + (counts.appears ?? 0) + (counts.flips ?? 0);
  const shown = all ? rows : rows.slice(0, 80);
  return (
    <Grid>
      <div className="card">
        <div className="chips-row small" style={{ gap: 10 }}>
          <label>Religion measure <select value={state.measure} onChange={(e) => set({ measure: e.target.value })} aria-label="Religion measure">
            {meta.measures.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          <label>Area <select value={area} onChange={(e) => setArea(e.target.value)} aria-label="Area">
            <option value="">All areas</option>{(d?.areas ?? []).map((a) => <option key={a} value={a}>{a}</option>)}</select></label>
          <label>Show <select value={show} onChange={(e) => setShow(e.target.value as Show)} aria-label="Show">
            {SHOW.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a figure" aria-label="Find a figure" style={{ width: 160 }} />
          <label>Years <input type="number" value={years.lo ?? d?.lo ?? ""} min={1945} max={2030} onChange={(e) => setYears((y) => ({ ...y, lo: +e.target.value, hi: y.hi ?? d?.hi }))}
            style={{ width: 70 }} aria-label="From year" />{" "}to <input type="number" value={years.hi ?? d?.hi ?? ""} min={1945} max={2030}
            onChange={(e) => setYears((y) => ({ ...y, hi: +e.target.value, lo: y.lo ?? d?.lo }))} style={{ width: 70 }} aria-label="To year" /></label>
        </div>
        <FactorChips factors={meta.factors} on={state.account} toggle={toggle} />
      </div>
      <div className="card">
        <div className="card-head">
          <h3>{d ? `Lines up with: ${d.measure.name}, ${d.lo}-${d.hi}` : "Lines up with"}</h3>
          <span style={{ display: "inline-flex", gap: 10 }}>
            <ResearchNote at="page.religion.scan" />
            {d && <CardAsk onAsk={() => openAsk({ title: `What ${d.measure.name} lines up with`, parts: [{ key: "data", kind: "data",
              label: `Links before and after ${factorWords}`, text: d.rows.filter((r) => r.status !== "none").slice(0, 60)
                .map((r) => `${r.name}: before ${sign(r.raw)}, after ${sign(r.after)} (90% ${sign(r.lo)} to ${sign(r.hi)}), ${r.grade}, ${STATUS[r.status]}, ${r.n} countries${r.depends ? `, rests on ${r.depends.join(", ")}` : ""}`).join("\n") }] })} />}
          </span>
        </div>
        {!d ? <p className="muted small">Testing every figure… (the first time after a build takes a little while)</p> : (
          <>
            {d.note ? <p className="small warn-text">{d.note}</p> : <p className="small">Tested against {d.tested} figures with at least 40 countries. After {factorWords}: <b>{held}</b> links hold up
              {counts.few ? `, ${counts.few} rest on a few countries` : ""}{counts.chance ? `, ${counts.chance} may be chance` : ""}, {counts.goes ?? 0} go away
              {counts.unclear ? `, ${counts.unclear} are too uncertain to call` : ""}, the rest hardly line up.</p>}
            {d.note ? null : !rows.length ? <p className="muted small">{show === "hold" && !area && !find ? "No link holds up once these are taken into account. " : "Nothing to show with these filters. "}
              <button className="link" onClick={() => setShow("all")}>Show all figures</button></p> : (
              <div style={{ overflowX: "auto" }}>
                <table className="small">
                  <thead><tr><th>Area</th><th>Figure</th><th style={{ minWidth: 200 }}>Before → after (−1 to +1)</th><th>Grade after</th><th>Countries</th><th>Reading</th></tr></thead>
                  <tbody>{shown.map((r) => (
                    <tr key={r.id}>
                      <td className="muted">{r.area}</td>
                      <td><button className="link" style={{ textAlign: "left" }} onClick={() => openLinks(r.id, d.lo, d.hi)}>{r.name}</button>
                        {r.logged && <span className="muted"> (logged)</span>}</td>
                      <td><Bar r={r} /><span className="muted" style={{ fontVariantNumeric: "tabular-nums" }}>{sign(r.raw)} → {sign(r.after)}</span></td>
                      <td>{r.grade}{r.status !== "none" && <span className="muted"> · {STATUS[r.status]}</span>}</td>
                      <td style={{ textAlign: "right" }}>{r.n}</td>
                      <td className="muted">{r.reading}{r.depends && <span style={{ color: "var(--ink)" }}> Rests on {r.depends.map((e) => nameOf(e)).join(", ")}: without {r.depends.length === 1 ? "it" : "them"} most of the link goes.</span>}</td>
                    </tr>))}
                  </tbody>
                </table>
                {rows.length > shown.length && <button className="link" onClick={() => setAll(true)}>Show all {rows.length}</button>}
              </div>)}
          </>)}
        <p className="caption">Each country is its average over the years; a smaller faith counted only to 2010 uses its last count. Grey tick: the link before; bar:
          the link left after {factorWords || "the ticked factors"} (orange: more of the measure goes with more of the figure; blue: with less); thin line: 90% range
          (re-sampling countries). Grades are strict, and corrected for testing hundreds of figures at once, so some links are marked
          &quot;may be chance&quot;. Each link is tried again without the five countries furthest out on the measure; if most of it goes, it &quot;rests on a few
          countries&quot;. A smaller faith is only tested when at least 8 countries have 1% or more. Left out: totals such as GDP in dollars (they mostly measure a
          country&apos;s size), indexes to a base year (they measure change since then), figures in local currency, and figures that are another measure of a factor
          held level (GDP per head with income held level). &quot;Goes away&quot; means most of the link goes once the factors are held level: it travels with them,
          or may work through them (income can be partly a result too). Click a figure for the full comparison. Patterns, not proof of cause.</p>
      </div>
    </Grid>
  );
}
