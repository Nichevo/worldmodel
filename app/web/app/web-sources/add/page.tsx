"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "@/lib/ai";
import { api, type FoundTables, type PageTable, type TablePreview, type TableSpec } from "@/lib/api";
import CountryChoice from "@/components/CountryChoice";
import Grid from "@/components/Grid";
import { JobPanel, useJob } from "@/components/Upkeep";

// Add a page: paste a page's address, pick one of its tables and which columns hold the
// country, the year and the figure, check the preview, then keep it as your own source. It is
// read again on its schedule, politely, and its figures sit beside every other indicator.

const EVERY: [number, string][] = [[1, "Every day"], [7, "Every week"], [30, "Every month"], [91, "Every 3 months"], [365, "Once a year"]];
const SCALE: [number, string][] = [[1, "As shown"], [1e3, "× 1,000 (in thousands)"], [1e6, "× 1 million (in millions)"], [1e9, "× 1 billion (in billions)"]];
const fmt = (v: number) => Math.abs(v) >= 1e5 ? v.toLocaleString(undefined, { maximumFractionDigits: 0 }) : v.toLocaleString(undefined, { maximumFractionDigits: 3 });
const colName = (t: PageTable, c: number) => t.headers[c] || `Column ${c + 1}`;
const isYear = (h: string) => /^(1[89]\d\d|20\d\d|2100)$/.test(h.trim());

function guessName(t: PageTable, spec: TableSpec, title: string) {
  if (spec.year_mode !== "headings" && spec.value_col != null) {
    const h = t.headers[spec.value_col];
    if (h && !/^column \d+$/i.test(h)) return h.replace(/\s*\(.*?\)\s*$/, "").slice(0, 60);
  }
  return (t.caption || t.near || title.split(/ [-–|] /)[0] || "").replace(/\s*\(.*?\)\s*$/, "").slice(0, 60);
}

function unitOf(t: PageTable, spec: TableSpec) {
  const h = spec.value_col != null ? t.headers[spec.value_col] ?? "" : `${t.caption} ${t.near}`;
  const m = h.match(/\(([^)]{1,30})\)\s*$/);
  return m ? m[1] : /%|percent/i.test(h) ? "%" : "";
}

export default function AddPagePage() {
  const [url, setUrl] = useState("");
  const [found, setFound] = useState<FoundTables | null>(null);
  const [pick, setPick] = useState<number | null>(null);
  const [spec, setSpec] = useState<TableSpec | null>(null);
  const [preview, setPreview] = useState<TablePreview | null>(null);
  const [previewErr, setPreviewErr] = useState("");
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("");
  const [every, setEvery] = useState(30);
  const [decimals, setDecimals] = useState(1);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [added, setAdded] = useState<{ id: string; indicator_id: string; note: string } | null>(null);
  const [over, setOver] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const { job, reload } = useJob();

  useEffect(() => {  // ?url=: start from a page (a link on Web sources or elsewhere)
    const u = new URLSearchParams(window.location.search).get("url");
    if (u) { setUrl(u); findTables(u); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const table = found && pick != null ? found.tables.find((t) => t.index === pick) ?? null : null;

  const choose = (t: PageTable, f: FoundTables | null = found) => {
    setPick(t.index);
    setSpec({ ...t.guess });
    setName(guessName(t, t.guess, f?.title ?? ""));
    setUnit(unitOf(t, t.guess));
    setAdded(null);
  };

  const got = (f: FoundTables) => {
    setFound(f);
    setPick(null); setSpec(null); setPreview(null); setAdded(null);
    if (f.url && !url) setUrl(f.url);
    const best = [...f.tables].sort((a, b) => b.countries - a.countries)[0];
    if (best && best.countries >= 3) choose(best, f);
  };

  async function findTables(u = url) {
    setBusy(true); setErr("");
    try { got(await api.myTablesFind(u)); } catch (e) { setErr(String((e as Error).message || e).replace(/^\d+: /, "")); setFound(null); }
    finally { setBusy(false); }
  }

  const dropPage = async (files: FileList | null) => {
    const f = files?.[0];
    if (!f) return;
    setBusy(true); setErr("");
    try { got(await api.myTablesFindFile(f, url)); } catch (e) { setErr(String((e as Error).message || e).replace(/^\d+: /, "")); }
    finally { setBusy(false); }
  };

  // The preview follows every change of columns (a short pause first).
  const specKey = JSON.stringify(spec);
  useEffect(() => {
    if (!found || !spec) return;
    setPreviewErr("");
    const t = setTimeout(() => {
      api.myTablesPreview(found.page_key, spec).then(setPreview)
        .catch((e) => { setPreview(null); setPreviewErr(String((e as Error).message || e).replace(/^\d+: /, "")); });
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [found?.page_key, specKey]);

  const set = (change: Partial<TableSpec>) => setSpec((s) => (s ? { ...s, ...change } : s));
  const setMode = (mode: TableSpec["year_mode"]) => {
    if (!table || !spec) return;
    const others = table.headers.map((_, c) => c).filter((c) => c !== spec.country);
    const numeric = others.filter((c) => table.numeric[c] >= table.rows * 0.5);
    if (mode === "headings") set({ year_mode: mode, value_cols: others.filter((c) => isYear(table.headers[c])) });
    else if (mode === "column") set({ year_mode: mode, year_col: spec.year_col ?? others[0], value_col: spec.value_col ?? numeric[0] ?? others[0] });
    else set({ year_mode: mode, year: spec.year ?? new Date().getFullYear() - 1, value_col: spec.value_col ?? numeric[0] ?? others[0] });
  };
  const match = (pageName: string, id: string) => setSpec((s) => (s ? { ...s, names: { ...(s.names ?? {}), [pageName]: id } } : s));

  const add = async () => {
    if (!found || !spec) return;
    setBusy(true); setErr("");
    try {
      const r = await api.myTablesAdd({ page_key: found.page_key, spec, name, unit, every_days: every, url: found.url || url, decimals });
      setAdded({ id: r.added.id, indicator_id: r.added.indicator_id, note: r.note });
      toast(`${r.added.name} added`);
      setTimeout(reload, 800);
    } catch (e) { setErr(String((e as Error).message || e).replace(/^\d+: /, "")); }
    finally { setBusy(false); }
  };

  const years = preview?.years ?? [];
  const yearText = years.length ? (years.length === 1 ? `${years[0]}` : `${years[0]}–${years[years.length - 1]}`) : "";
  const shown = useMemo(() => (preview?.rows ?? []).slice(0, 60), [preview]);

  return (
    <Grid>
      <div>
        <p className="small" style={{ margin: 0 }}><Link href="/web-sources">Web sources</Link> /</p>
        <h1 style={{ marginTop: 4 }}>Add a page</h1>
        <p className="ink-2" style={{ marginTop: 0, maxWidth: 740 }}>
          Any page with a table of countries can become a source of your own. Paste its address, pick the table and its columns,
          check the preview, and the app reads it again on the schedule you choose, politely, like its other sources.
        </p>
      </div>

      <div className="card" style={{ display: "grid", gap: 10 }}>
        <h3 style={{ margin: 0 }}>1. The page</h3>
        <form style={{ display: "flex", gap: 8, flexWrap: "wrap" }} onSubmit={(e) => { e.preventDefault(); findTables(); }}>
          <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://en.wikipedia.org/wiki/List_of_countries_by_..."
            aria-label="Page address" style={{ flex: "1 1 420px", minWidth: 0 }} />
          <button type="submit" disabled={busy || !url.trim()}>{busy && !found ? "Reading the page…" : "Find tables"}</button>
        </form>
        <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); dropPage(e.dataTransfer.files); }}
          className="small muted" style={{ border: `2px dashed ${over ? "var(--accent)" : "var(--axis)"}`, borderRadius: 8, padding: "8px 12px" }}>
          Site turns the app away, or builds its table in your browser? Save the page from your browser and drop it here, or{" "}
          <button className="link small" onClick={() => fileInput.current?.click()}>choose the saved page</button>.
          <input ref={fileInput} type="file" hidden accept=".html,.htm,.xhtml" aria-label="Choose a saved page"
            onChange={(e) => { dropPage(e.target.files); e.target.value = ""; }} />
        </div>
        {err && <p className="error" style={{ margin: 0 }}>{err}</p>}
      </div>

      {found && (
        <div className="card" style={{ display: "grid", gap: 10 }}>
          <h3 style={{ margin: 0 }}>2. The table <span className="small muted" style={{ fontWeight: 400 }}>
            {found.title ? `${found.title} · ` : ""}{found.tables.length} table{found.tables.length === 1 ? "" : "s"} found</span></h3>
          {found.note && <p className="muted" style={{ margin: 0 }}>{found.note}</p>}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 10 }}>
            {found.tables.map((t) => (
              <button key={t.index} onClick={() => choose(t)} aria-pressed={pick === t.index}
                style={{ textAlign: "left", display: "block", padding: 10, borderRadius: 8, whiteSpace: "normal",
                  border: pick === t.index ? "2px solid var(--accent)" : "1px solid var(--grid)", background: pick === t.index ? "var(--surface-2)" : undefined }}>
                <b>{(t.caption || t.near || `Table ${t.index + 1}`).slice(0, 80)}</b>
                <div className="small muted">{t.rows} rows · {t.columns} columns · {t.countries ? `${t.countries} countries` : "no countries found"}</div>
                <div className="small" style={{ marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.headers.slice(0, 6).join(" · ")}</div>
                {t.sample.slice(0, 2).map((r, i) => (
                  <div key={i} className="small muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.slice(0, 6).join(" · ")}</div>
                ))}
              </button>
            ))}
          </div>
        </div>
      )}

      {table && spec && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "flex-start" }}>
          <div className="card" style={{ flex: "1 1 340px", minWidth: 0, display: "grid", gap: 10 }}>
            <h3 style={{ margin: 0 }}>3. The columns</h3>
            <label>Country in{" "}
              <select value={spec.country} onChange={(e) => set({ country: +e.target.value })}>
                {table.headers.map((_, c) => <option key={c} value={c}>{colName(table, c)}</option>)}
              </select>
            </label>
            <div className="seg" role="group" aria-label="Years">
              {([["headings", "Years across the top"], ["column", "A year column"], ["fixed", "One year"]] as [TableSpec["year_mode"], string][]).map(([k, label]) => (
                <button key={k} className={spec.year_mode === k ? "on" : ""} aria-pressed={spec.year_mode === k} onClick={() => setMode(k)}>{label}</button>
              ))}
            </div>
            {spec.year_mode === "headings" && (
              <div className="small" style={{ display: "flex", flexWrap: "wrap", gap: "4px 12px" }}>
                {table.headers.map((h, c) => c !== spec.country && (
                  <label key={c}><input type="checkbox" checked={(spec.value_cols ?? []).includes(c)}
                    onChange={(e) => set({ value_cols: e.target.checked ? [...(spec.value_cols ?? []), c].sort((a, b) => a - b) : (spec.value_cols ?? []).filter((x) => x !== c) })} />
                    {" "}{colName(table, c)}</label>
                ))}
              </div>
            )}
            {spec.year_mode === "column" && (
              <label>Year in{" "}
                <select value={spec.year_col ?? ""} onChange={(e) => set({ year_col: +e.target.value })}>
                  {table.headers.map((_, c) => c !== spec.country && <option key={c} value={c}>{colName(table, c)}</option>)}
                </select>
              </label>
            )}
            {spec.year_mode === "fixed" && (
              <label>The figures are for{" "}
                <input type="number" min={1800} max={2100} value={spec.year ?? ""} style={{ width: 90 }}
                  onChange={(e) => set({ year: +e.target.value })} aria-label="Year" />
                <span className="small muted"> (each read keeps this year; change it when the page moves on)</span>
              </label>
            )}
            {spec.year_mode !== "headings" && (
              <label>Figure in{" "}
                <select value={spec.value_col ?? ""} onChange={(e) => { set({ value_col: +e.target.value }); setName(guessName(table, { ...spec, value_col: +e.target.value }, found?.title ?? "")); }}>
                  {table.headers.map((_, c) => c !== spec.country && c !== spec.year_col &&
                    <option key={c} value={c}>{colName(table, c)}{table.numeric[c] < table.rows * 0.5 ? " (mostly not numbers)" : ""}</option>)}
                </select>
              </label>
            )}
            <label>Numbers{" "}
              <select value={spec.scale ?? 1} onChange={(e) => set({ scale: +e.target.value })}>
                {SCALE.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>

            <h3 style={{ margin: "8px 0 0" }}>4. Keep it</h3>
            <label>Name <input value={name} onChange={(e) => setName(e.target.value)} style={{ width: "100%" }} aria-label="Name" /></label>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
              <label>Unit <input value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="kg, %, US$…" style={{ width: 110 }} aria-label="Unit" /></label>
              <label>Decimals <input type="number" min={0} max={6} value={decimals} onChange={(e) => setDecimals(+e.target.value)} style={{ width: 60 }} aria-label="Decimals" /></label>
              <label>Read it again{" "}
                <select value={every} onChange={(e) => setEvery(+e.target.value)}>{EVERY.map(([d, l]) => <option key={d} value={d}>{l}</option>)}</select>
              </label>
            </div>
            <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
              <button disabled={busy || !name.trim() || !preview?.count || !!added} onClick={add}>Add as my source</button>
              {!found?.url && !url && <span className="small muted">No address: you save the page again by hand for newer figures.</span>}
            </div>
            {added && (
              <div className="small" style={{ display: "grid", gap: 4 }}>
                <span><b>Added.</b> {added.note}</span>
                <span><Link href={`/indicator/${added.indicator_id}`}>See it as an indicator</Link> (after the read finishes) ·{" "}
                  <Link href="/web-sources#your-tables">Your tables</Link></span>
              </div>
            )}
            {job?.kind === "scrape" && added && <JobPanel job={job} />}
          </div>

          <div className="card" style={{ flex: "2 1 420px", minWidth: 0, display: "grid", gap: 8 }}>
            <h3 style={{ margin: 0 }}>Preview</h3>
            {previewErr && <p className="error" style={{ margin: 0 }}>{previewErr}</p>}
            {preview && (
              <>
                <p className="small" style={{ margin: 0 }}>
                  <b>{preview.count.toLocaleString()}</b> figures for <b>{preview.countries}</b> countries{yearText ? `, ${yearText}` : ""}.
                  {preview.count === 0 && <span className="error"> Those columns give no figures; try others.</span>}
                </p>
                {preview.missed.length > 0 && (
                  <details open={preview.missed.length <= 8}>
                    <summary className="small"><b>{preview.missed.length}</b> name{preview.missed.length === 1 ? "" : "s"} not matched to a country (left out unless you match them)</summary>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 16px", marginTop: 6 }} className="small">
                      {preview.missed.slice(0, 40).map((m) => <CountryChoice key={m} label={m} value={spec.names?.[m] ?? ""} onChange={(id) => match(m, id)} />)}
                    </div>
                    <p className="small muted" style={{ margin: "4px 0 0" }}>Totals and regions (World, Europe…) can stay unmatched.</p>
                  </details>
                )}
                <div className="table-scroll" style={{ maxHeight: 460 }}>
                  <table className="summary-table">
                    <thead><tr><th>Country</th><th>On the page</th><th>Year</th><th style={{ textAlign: "right" }}>{name || "Figure"}{unit ? ` (${unit})` : ""}</th></tr></thead>
                    <tbody>
                      {shown.map((r, i) => (
                        <tr key={i}><td>{r.entity}</td><td className="muted">{r.name !== r.entity ? r.name : ""}</td><td>{r.year}</td>
                          <td style={{ textAlign: "right" }}>{fmt(r.value)}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {preview.count > shown.length && <p className="small muted" style={{ margin: 0 }}>First {shown.length} of {preview.count.toLocaleString()} shown.</p>}
              </>
            )}
          </div>
        </div>
      )}
    </Grid>
  );
}
