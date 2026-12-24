"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "@/lib/ai";
import { api, type MyTable, type WebSource, type WebSources } from "@/lib/api";
import Grid from "@/components/Grid";
import { JobPanel, useJob } from "@/components/Upkeep";

// Web sources: every source read from web pages (scrape.bat) or saved from your own browser
// (verify.bat), in one list, with one button per row that does the right thing: read it now,
// save its pages, or check where a moved page went. The buttons run the same tools as the .bat
// files, as app jobs.

type Show = "all" | "needs" | "app" | "you";

const STATE: Record<WebSource["state"], { label: string; cls: string }> = {
  changed: { label: "Layout changed", cls: "state-failing" },
  due: { label: "Pages to save", cls: "state-due" },
  stopped: { label: "Stopped", cls: "state-failing" },
  fine: { label: "Fine", cls: "state-ok" },
  fresh: { label: "Saved recently", cls: "state-ok" },
};

const day = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "");

function howItComes(r: WebSource): string {
  if (r.on_demand) return r.run || "Read when you ask, from its own button";
  if (r.app_reads && r.method === "verify") return "App reads web pages, but the site keeps refusing, so for now you save them";
  if (r.app_reads) return r.reads || "App reads web pages";
  const n = r.pages.filter((p) => !p.only_by_name).length;
  return `You save ${n} page${n === 1 ? "" : "s"} in your own browser: the site checks you are a person`;
}

function lastTime(r: WebSource) {
  const run = r.last_run;
  return (
    <>
      {run ? <div>{day(run.at)}: {run.read} of {run.planned} page{run.planned === 1 ? "" : "s"} read</div>
        : r.last_loaded ? <div>Loaded {day(r.last_loaded)}</div> : <div className="muted">Not read yet</div>}
      {r.check && <div className={r.check.ok ? "muted" : "error"}>Checked {day(r.check.at)}: {r.check.note.slice(0, 160)}</div>}
    </>
  );
}

function FindCard({ r, onChange }: { r: WebSource; onChange: (d: WebSources) => void }) {
  const f = r.find!;
  const act = (p: Promise<WebSources>, done: string) => p.then((d) => { onChange(d); toast(done); }).catch((e) => toast(String(e.message || e)));
  return (
    <div className="card" id={`find-${r.source_id}`}>
      <span className="pill state-failing">Layout changed {day(f.at)}</span>
      <h2 style={{ margin: "8px 0 4px" }}>{r.name}: the page did not look like before</h2>
      <p className="small ink-2" style={{ margin: 0 }}>
        Looked for <code>{f.looked_for || "the page"}</code> on <a href={f.url} target="_blank" rel="noreferrer">{f.url}</a> ({f.problem}).
        Rather than stop there, the reader looked in {f.asked} place{f.asked === 1 ? "" : "s"} pages usually move to. Nothing new is used until you choose it.
      </p>
      <div className="table-scroll" style={{ marginTop: 8 }}>
        <table className="summary-table">
          <thead><tr><th>Where it looked</th><th>What it found</th><th /></tr></thead>
          <tbody>
            {f.found.length === 0 && <tr><td colSpan={3} className="muted small">Nowhere had it.</td></tr>}
            {f.found.map((x) => (
              <tr key={x.url}>
                <td className="small"><b>{x.label}</b><div className="muted" style={{ wordBreak: "break-all" }}>{x.url}</div></td>
                <td className="small">
                  <span className={`pill ${x.usable ? "state-ok" : x.ok ? "state-due" : "state-off"}`}>
                    {x.usable ? "Looks right" : x.ok ? "Needs a fix" : "No"}</span> {x.note}
                </td>
                <td>{x.usable && <button onClick={() => act(api.webMove(r.source_id, f.url, x.url), "Used from now on; Read now to fetch it")}>Use this from now on</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small" style={{ marginBottom: 0 }}>
        <button className="link small" onClick={() => act(api.webDismiss(r.source_id), "Kept for a fix in the app")}>None of these: keep it for a fix</button>
        {" "}<span className="muted">A place marked &quot;needs a fix&quot; holds the data in another form (a script&apos;s data file, say); it is where a code fix should point the reader.</span>
      </p>
    </div>
  );
}

const EVERY: Record<number, string> = { 1: "every day", 7: "every week", 30: "every month", 91: "every 3 months", 365: "once a year" };

// Tables you added from any page (Add a page): what is loaded from each, when it is read next.
function YourTables({ busy, onJob }: { busy: boolean; onJob: () => void }) {
  const [tables, setTables] = useState<MyTable[] | null>(null);
  useEffect(() => { api.myTables().then((d) => setTables(d.tables)).catch(() => setTables([])); }, []);
  const act = (p: Promise<{ note?: string; tables?: MyTable[] }>) =>
    p.then((d) => { if (d.tables) setTables(d.tables); if (d.note) toast(d.note); onJob(); }).catch((e) => toast(String(e.message || e)));
  return (
    <div className="card" id="your-tables">
      <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
        <h2 style={{ margin: 0 }}>Your tables</h2>
        <span className="small muted">Tables from any page, kept as sources of your own.</span>
        <span style={{ flex: 1 }} />
        <Link className="button" href="/web-sources/add">Add a page</Link>
      </div>
      {tables && tables.length === 0 && (
        <p className="small muted" style={{ marginBottom: 0 }}>None yet. Paste the address of any page with a table of countries (a Wikipedia list, a
          statistics office page) and pick its columns; it is read again on the schedule you choose.</p>
      )}
      {tables && tables.length > 0 && (
        <div className="table-scroll" style={{ marginTop: 8 }}>
          <table className="summary-table">
            <thead><tr><th>Figure</th><th>Loaded</th><th>Read</th><th /></tr></thead>
            <tbody>
              {tables.map((t) => (
                <tr key={t.id}>
                  <td><Link href={`/indicator/${t.indicator_id}`}><b>{t.name}</b></Link>{t.unit ? <span className="muted"> ({t.unit})</span> : null}
                    <div className="small muted">{t.url ? <a href={t.url} target="_blank" rel="noreferrer">{t.site}</a> : "a page you saved"}</div></td>
                  <td className="small">{t.rows ? `${t.rows.toLocaleString()} figures, ${t.countries} countries${t.first ? `, ${t.first === t.last ? t.first : `${t.first}–${t.last}`}` : ""}` : <span className="muted">Not loaded yet</span>}</td>
                  <td className="small">{t.read_at ? `${day(t.read_at)}, ` : ""}
                    <select value={t.every_days} aria-label={`How often ${t.name} is read`}
                      onChange={(e) => act(api.myTablesEdit(t.id, { every_days: +e.target.value }))}>
                      {Object.entries(EVERY).map(([d, l]) => <option key={d} value={d}>{l}</option>)}
                    </select>
                  </td>
                  <td style={{ whiteSpace: "nowrap" }}>
                    <button disabled={busy || !t.url} onClick={() => act(api.myTablesRead(t.id))}>Read now</button>{" "}
                    <button className="link small" onClick={() => { if (window.confirm(`Stop using ${t.name}? Its figures leave your data.`)) act(api.myTablesDelete(t.id)); }}>Remove</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function WebSourcesPage() {
  const [data, setData] = useState<WebSources | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [show, setShow] = useState<Show>("all");
  const { job, start, reload } = useJob();
  const load = useCallback(() => api.webSources().then((d) => { setData(d); setErr(null); }).catch((e) => setErr(String(e.message || e))), []);
  useEffect(() => { load(); }, [load]);

  const run = async (kind: "scrape" | "check" | "weblist", sources?: string[]) => {
    try {
      await api.webRun(kind, sources);
      reload();
    } catch (e) { toast(String((e as Error).message || e)); }
  };

  const rows = useMemo(() => (data?.sources ?? []).filter((r) => {
    if (show === "needs") return r.state === "changed" || r.state === "due" || r.state === "stopped";
    if (show === "app") return r.app_reads || r.on_demand;
    if (show === "you") return r.pages.length > 0 && !r.on_demand;
    return true;
  }), [data, show]);

  if (err) return <div><h1>Web sources</h1><p className="error">{err}</p></div>;
  if (!data) return <div><h1>Web sources</h1><p className="muted">Loading…</p></div>;
  const all = data.sources;
  const count = (f: (r: WebSource) => boolean) => all.filter(f).length;
  const duePages = all.reduce((n, r) => n + r.due_pages, 0);
  const dueSites = count((r) => r.due_pages > 0);
  const changed = all.filter((r) => r.find);
  const busy = !!job?.running;
  const watching = data.queue.running;

  return (
    <Grid>
      <div>
        <h1>Web sources</h1>
        <p className="ink-2" style={{ marginTop: 0, maxWidth: 760 }}>
          Every source that comes from web pages, in one list. The app reads what it can by itself, politely (at
          least {data.gap_seconds ?? 6} s between pages, stopping at the first refusal), and asks you only for the pages a site keeps
          from programs. The buttons run the same tools as <code>.\scrape.bat</code> and <code>.\verify.bat</code>, which keep working
          and take the same names.
        </p>
      </div>

      {!data.written_at && (
        <div className="card">
          <p style={{ marginTop: 0 }}>The list of pages has not been made yet. It is made by <code>.\update.bat</code>, each scrape and each verify.</p>
          <button disabled={busy} onClick={() => run("weblist")}>Make the list now</button>
        </div>
      )}

      <div className="tiles">
        <div className="card tile"><div className="label">No problems</div><div className="value">{count((r) => r.state === "fine" || r.state === "fresh")}</div></div>
        <div className="card tile" style={duePages ? { background: "var(--warn-bg)" } : undefined}>
          <div className="label">Pages for you to save</div><div className="value">{duePages}</div>
          <div className="meta">{dueSites ? `from ${dueSites} site${dueSites === 1 ? "" : "s"}` : "none due"}</div>
          {duePages > 0 && <Link href="/web-sources/save" className="small"><b>{watching ? "Carry on saving" : "Start saving"}</b></Link>}
        </div>
        <div className="card tile"><div className="label">Layout changed</div><div className="value">{changed.length}</div>
          {changed.length > 0 && <a href={`#find-${changed[0].source_id}`} className="small"><b>Look at it</b></a>}</div>
        <div className="card tile"><div className="label">Stopped last time</div><div className="value">{count((r) => r.state === "stopped")}</div></div>
      </div>

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button disabled={busy} onClick={() => run("scrape")} title="Read every scraping source now, one site after another, then build (scrape.bat)">Read all now</button>
        <button disabled={busy} onClick={() => run("check")} title="Ask each site for one page and load nothing (scrape.bat --check)">Check all</button>
        <Link className="button" href="/web-sources/add" title="Use a table on any web page as a source of your own">Add a page</Link>
        <span className="small muted">Check all asks each site for one page and loads nothing, so you know what works before a refresh.</span>
        <span style={{ flex: 1 }} />
        <div className="seg" role="group" aria-label="Show">
          {([["all", `All ${all.length}`], ["needs", `Needs you ${count((r) => ["changed", "due", "stopped"].includes(r.state))}`],
            ["app", "App reads"], ["you", "You save"]] as [Show, string][]).map(([k, label]) => (
            <button key={k} className={show === k ? "on" : ""} aria-pressed={show === k} onClick={() => setShow(k)}>{label}</button>
          ))}
        </div>
      </div>

      {job?.kind && ["scrape", "check", "watch", "weblist", "load"].includes(job.kind) && <JobPanel job={job} onDone={load} />}

      {changed.map((r) => <FindCard key={r.source_id} r={r} onChange={setData} />)}

      <YourTables busy={busy} onJob={reload} />

      <div className="card">
        <div className="table-scroll">
          <table className="summary-table">
            <thead><tr><th>Source</th><th>How it comes</th><th style={{ minWidth: 130 }}>Last time</th><th style={{ minWidth: 150 }}>Now</th><th /></tr></thead>
            <tbody>
              {rows.map((r) => {
                const st = STATE[r.state];
                return (
                  <tr key={r.source_id}>
                    <td><b>{r.name}</b><div className="small muted">{r.site}{r.names.length ? ` · scrape.bat ${r.names[0]}` : ""}</div></td>
                    <td className="small">{howItComes(r)}
                      {r.why && r.method !== "site" && <div className="muted">Switched {day(r.retry_from) ? `; the site is tried again ${day(r.retry_from)}` : ""}</div>}
                    </td>
                    <td className="small">{lastTime(r)}</td>
                    <td className="small">
                      {!r.on_demand && <span className={`pill ${st.cls}`}>{st.label}</span>}
                      {r.state_note && r.state_note !== st.label && <div className={r.state === "stopped" ? "error" : "muted"}>{r.state_note.slice(0, 220)}</div>}
                      {r.moves.map((m) => (
                        <div key={m.from} className="muted">Reads a new place you chose {day(m.at)}{" "}
                          <button className="link small" onClick={() => api.webUnmove(r.source_id, m.from).then(setData).catch((e) => toast(String(e.message || e)))}>Undo</button></div>
                      ))}
                    </td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      {r.state === "changed" ? <a className="button" href={`#find-${r.source_id}`}>Check the fix</a>
                        : r.due_pages > 0 ? <Link className="button" href="/web-sources/save">Save its pages</Link>
                        : r.app_reads ? <button disabled={busy} onClick={() => run("scrape", [r.source_id])}>Read now</button>
                        : r.pages.length > 0 ? <Link className="button" href={`/web-sources/save?pages=${encodeURIComponent(r.pages.filter((p) => !p.only_by_name).map((p) => p.id).join(","))}`}>Save again</Link>
                        : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {rows.length === 0 && <p className="small muted">Nothing here.</p>}
      </div>
      <p className="small muted">
        Each scraper stops at its first problem, so a site is never pushed. How each source is fetched (from the site, verify.bat or
        your file) is chosen on <Link href="/data#fetch-methods">Data status</Link>.
      </p>
    </Grid>
  );
}
