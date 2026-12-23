"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import DeadEnd from "@/components/DeadEnd";
import Grid, { Guarded } from "@/components/Grid";
import { api, type GuideExplain, type GuideFile, type GuideSource, type GuideTable } from "@/lib/api";
import { HOW_CLASS, ago, bytes, seconds } from "@/lib/guide";
import { useTabName } from "@/lib/tabname";

type Tab = "about" | "how" | "sends" | "keep" | "history";
const TABS: [Tab, string][] = [["about", "About and API"], ["how", "How it works"], ["sends", "What it sends"], ["keep", "What we keep"], ["history", "Refresh history"]];

// One source in the Source guide: what it is and how its API works, what its files hold,
// what the warehouse keeps from it (columns with meanings, units and example rows) and its vintages.
export default function GuideSourcePage() {
  const { id } = useParams<{ id: string }>();
  const [g, setG] = useState<GuideSource | null>(null);
  const [error, setError] = useState<string | null>(null);
  useTabName(g?.source.name);
  const [tab, setTab] = useState<Tab>("about");
  useEffect(() => {
    const h = window.location.hash.slice(1) as Tab;
    if (TABS.some(([t]) => t === h)) setTab(h);
    api.guideSource(id).then(setG).catch((e) => setError(String(e.message || e)));
  }, [id]);
  const pick = (t: Tab) => { setTab(t); window.history.replaceState(null, "", `#${t}`); };

  if (error) return <DeadEnd what="data source" id={id} error={error} list={{ href: "/guide", label: "All data sources" }} />;
  if (!g) return <p className="muted">Loading…</p>;
  const s = g.source;
  // A live feed keeps nothing, so it has only About and How it works; a tab with nothing to show is left out.
  const shown = TABS.filter(([t]) => (t !== "how" || g.explain) && (t !== "sends" || g.profile.files)
    && (g.how !== "live" || t === "about" || t === "how"));
  const now: Tab = shown.some(([t]) => t === tab) ? tab : "about";
  return (
    <Grid>
      <div>
        <p className="small muted" style={{ margin: 0 }}><Link href="/guide">Source guide</Link> ›</p>
        <h1 style={{ marginBottom: 2 }}>{s.name}</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          {s.publisher} · <code>{s.id}</code> · <span className={`status ${HOW_CLASS[g.how]}`}>{g.how_label}</span>
          {g.fetch.last_error && <> <span className="status warn" title={g.fetch.last_error}>last refresh failed</span></>}
        </p>
        {shown.length > 1 && <div className="tabs" role="tablist">
          {shown.map(([t, label]) => <button key={t} role="tab" aria-pressed={now === t} onClick={() => pick(t)}>{label}</button>)}
        </div>}
      </div>
      {now === "about" && <About g={g} />}
      {now === "how" && g.explain && <HowItWorks e={g.explain} />}
      {now === "sends" && <Sends g={g} />}
      {now === "keep" && <Keep g={g} />}
      {now === "history" && <History g={g} />}
    </Grid>
  );
}

function About({ g }: { g: GuideSource }) {
  const s = g.source;
  const c = g.code;
  const pauses = c.pauses ?? [];
  const facts: [string, string][] = [
    ["Updates", s.cadence],
    ["Key", g.api.env.length ? g.api.env.join(", ") : g.how === "file" ? "None (a file you save)" : "None"],
    ["Fetched", c.fetch_every_days === undefined ? (g.how === "file" ? "from your file" : g.how === "live" ? "live, while you look" : "on refresh") : c.fetch_every_days ? `when ${c.fetch_every_days} day${c.fetch_every_days === 1 ? "" : "s"} old` : c.manual ? "from your file" : c.frozen ? "once (an archive)" : "every refresh"],
    ...(g.how === "live" ? [] : [["Rows kept", g.rows.toLocaleString("en")] as [string, string]]),
  ];
  return (
    <Guarded>
      <div className="card">
        <div className="facts-row" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
          {facts.map(([k, v]) => <div key={k}><div className="small muted">{k}</div><b>{v}</b></div>)}
        </div>
      </div>
      {g.unlocks && <div className="card">
        <h3>What it powers</h3>
        <p className="ink-2">{g.unlocks}</p>
        {g.how === "live" && <p className="caption">A live feed: the app asks it while you use the page it feeds, so nothing from it is stored in the warehouse.{g.explain ? " How it works explains what it sends, field by field." : ""}</p>}
      </div>}
      {c.description && <div className="card">
        <h3>What it is</h3>
        {c.description.split("\n\n").map((p, i) => <p key={i} className="ink-2">{p}</p>)}
        {c.module && <p className="caption">From the notes in the connector code, connectors/{c.module}.</p>}
      </div>}
      <div className="card">
        <h3>API and download notes</h3>
        <dl className="guide-dl">
          <dt>Site</dt><dd>{s.url ? <a href={s.url} target="_blank" rel="noreferrer">{s.url}</a> : "–"}</dd>
          {s.docs_url && <><dt>Official docs</dt><dd><a href={s.docs_url} target="_blank" rel="noreferrer">{s.docs_url}</a></dd></>}
          {(c.urls?.length ?? 0) > 0 && <><dt>Addresses in the code</dt><dd>{c.urls!.map((u) => <div key={u}><code>{u}</code></div>)}
            <div className="small muted">Parts in {"{ }"} are filled in by the code (a year, a page, a country).</div></dd></>}
          {g.addresses.length > 0 && <><dt>Last answered</dt><dd>{g.addresses.map((u) => <div key={u}><code>{u}</code></div>)}</dd></>}
          <dt>Key</dt><dd>{g.api.env.length ? <>
            {g.api.env.map((e) => <code key={e} style={{ marginRight: 6 }}>{e}</code>)} in .env, or pasted in Settings.
            {g.api.signup && <> Get one: <a href={g.api.signup} target="_blank" rel="noreferrer">{g.api.signup}</a>.</>}
            {g.api.how_to_get && <div className="small ink-2">{g.api.how_to_get}</div>}</> : "None needed"}</dd>
          {g.api.limits && <><dt>Limits</dt><dd>{g.api.limits}</dd></>}
          {(pauses.length > 0 || (c.retry_waits?.length ?? 0) > 0) && <><dt>Pace</dt><dd>
            {pauses.length ? `Waits ${pauses.map(seconds).join(" or ")} between requests. ` : ""}
            {c.retry_waits?.length ? `After a "too many requests" or "busy" answer it waits ${c.retry_waits.map(seconds).join(", then ")} and tries again.` : ""}
          </dd></>}
          {c.switch && <><dt>Switch</dt><dd>Settings: <code>{c.switch}</code></dd></>}
          {c.pack && <><dt>Country pack</dt><dd>Only while the {c.pack.toUpperCase()} pack is on in Settings</dd></>}
          {g.manual_folder && <><dt>Your file</dt><dd>Save it in <code>{g.manual_folder}</code>, then run <code>.\load.bat {s.id}</code></dd></>}
          <dt>Licence</dt><dd>{s.licence_url ? <a href={s.licence_url} target="_blank" rel="noreferrer">{s.licence}</a> : s.licence}
            {s.attribution && <div className="small muted">Credit: {s.attribution}</div>}</dd>
        </dl>
      </div>
    </Guarded>
  );
}

// A plain explanation of a live feed: what it is, how the app asks it, how the key is sent,
// and for each kind of answer a sample in the service's own layout with its fields explained.
function HowItWorks({ e }: { e: GuideExplain }) {
  return (
    <>
      <div className="card">
        <h3>What it is and how the app uses it</h3>
        <p className="ink-2">{e.explain}</p>
        <dl className="guide-dl">
          {e.ask && <><dt>Asking it</dt><dd>{e.ask}</dd></>}
          {e.sign_in && <><dt>The key</dt><dd>{e.sign_in}</dd></>}
        </dl>
        {e.request && <><div className="small muted" style={{ marginTop: 8 }}>What the app sends</div><pre className="guide-pre">{e.request}</pre></>}
        {e.notes?.length ? <ul className="small ink-2">{e.notes.map((n) => <li key={n}>{n}</li>)}</ul> : null}
      </div>
      {(e.messages ?? []).map((m) => (
        <div className="card" key={m.name}>
          <h3>What comes back: <code>{m.name}</code></h3>
          {m.about && <p className="ink-2">{m.about}</p>}
          {m.sample && <><div className="small muted">Sample (shortened, made-up values, real layout)</div><pre className="guide-pre">{m.sample}</pre></>}
          {m.fields?.length ? (
            <div style={{ overflowX: "auto" }}>
              <table>
                <thead><tr><th>Field</th><th>What it holds</th><th>Unit</th><th>Example</th></tr></thead>
                <tbody>
                  {m.fields.map(([name, meaning, unit, ex]) => (
                    <tr key={name}><td className="nowrap"><code>{name}</code></td><td className="small">{meaning}</td><td className="small">{unit}</td><td className="small"><code>{ex}</code></td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      ))}
    </>
  );
}

function Fields({ f }: { f: GuideFile }) {
  return (
    <div>
      <p className="small ink-2" style={{ margin: "4px 0" }}>
        <code>{f.name}</code> · {f.format ?? "file"} · {bytes(f.bytes)}
        {f.list_at && <> · records at <code>{f.list_at}</code>{f.items ? `, ${f.items.toLocaleString("en")} of them` : ""}</>}
        {f.sheet && <> · sheet {f.sheet}</>}
        {f.rows_read !== undefined && <> · first {f.rows_read.toLocaleString("en")} rows read</>}
        {f.note && <> · <span className="muted">{f.note}</span></>}
      </p>
      {f.fields && f.fields.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table>
            <thead><tr><th>Field</th><th>Type</th><th className="num">Empty</th><th>Examples</th><th>In the code</th></tr></thead>
            <tbody>
              {f.fields.map((x) => (
                <tr key={x.name}>
                  <td><code>{x.name}</code></td><td className="small">{x.type}</td>
                  <td className="num">{Math.round(x.empty * 100)}%</td>
                  <td className="small">{x.examples.join(" · ")}</td>
                  <td className="small">{x.named ? "✓ named" : <span className="muted">not named</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {f.member_count !== undefined && <p className="small muted">{f.member_count} files inside{f.members?.length ? `: ${f.members.slice(0, 8).map((m) => m.name).join(", ")}${f.member_count > 8 ? "…" : ""}` : ""}</p>}
      {f.inside?.map((x) => <div key={x.name} style={{ marginLeft: 12 }}><Fields f={x} /></div>)}
    </div>
  );
}

function Sends({ g }: { g: GuideSource }) {
  const p = g.profile;
  if (!p.files) {
    return <div className="card"><p className="muted">No profile of this source&apos;s files yet. One is made after its next download
      (or by update.bat for the files already saved), unless Settings switches file profiles off.</p></div>;
  }
  return (
    <div className="card">
      <p className="small ink-2" style={{ marginTop: 0 }}>
        The last download ({p.vintage}): {p.file_count} file{p.file_count === 1 ? "" : "s"}, {bytes(p.bytes)}.
        {p.kinds && p.kinds.length > 1 && <> Kinds: {p.kinds.map((k) => `${k.example}${k.files > 1 ? ` and ${k.files - 1} like it` : ""}`).join("; ")}.</>}
        {" "}“In the code” marks a field the connector names, so it is most likely read; the others are what the site offers that is not used yet.
      </p>
      {p.files.map((f) => <Fields key={f.name} f={f} />)}
    </div>
  );
}

function TableCard({ t }: { t: GuideTable }) {
  const [empty, setEmpty] = useState(false);
  const cols = t.columns.filter((c) => empty || c.filled);
  const hidden = t.columns.length - t.columns.filter((c) => c.filled).length;
  const shown = t.examples.length ? Object.keys(t.examples[0]) : [];
  return (
    <div className="card">
      <div className="card-head"><h3>{t.table} · {t.rows.toLocaleString("en")} rows</h3></div>
      <p className="caption" style={{ marginTop: 0 }}>{t.description}</p>
      {t.indicators && t.indicators.length > 0 && (
        <div style={{ overflowX: "auto", marginBottom: 8 }}>
          <table>
            <thead><tr><th>Indicator</th><th>Series at the source</th><th>Unit</th><th>Years</th><th className="num">Places</th><th className="num">Rows</th><th>Groups add up by</th></tr></thead>
            <tbody>
              {t.indicators.map((i) => (
                <tr key={i.indicator_id}>
                  <td><Link href={`/indicator/${i.indicator_id}`}>{i.name ?? i.indicator_id}</Link><div className="small muted">{i.indicator_id}</div></td>
                  <td className="small"><code>{i.series ?? ""}</code></td><td className="small">{i.unit}</td>
                  <td className="nowrap">{i.first_year === i.last_year ? i.first_year : `${i.first_year}–${i.last_year}`}</td>
                  <td className="num">{i.places}</td><td className="num">{i.rows.toLocaleString("en")}</td><td className="small">{i.agg_method ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div style={{ overflowX: "auto" }}>
        <table>
          <thead><tr><th>Column</th><th>Type</th><th>Meaning</th><th>Unit</th><th className="num">Filled</th></tr></thead>
          <tbody>
            {cols.map((c) => (
              <tr key={c.name} className={c.filled ? "" : "muted"}>
                <td><code>{c.name}</code></td><td className="small">{c.type.toLowerCase()}</td><td className="small">{c.meaning}</td>
                <td className="small ink-2">{c.unit}</td><td className="num">{Math.round((c.filled / Math.max(t.rows, 1)) * 100)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {hidden > 0 && <button className="link small" onClick={() => setEmpty(!empty)}>
        {empty ? "Hide" : "Show"} {hidden} column{hidden === 1 ? "" : "s"} this source leaves empty</button>}
      {t.examples.length > 0 && (
        <details style={{ marginTop: 6 }}>
          <summary className="small">{t.examples.length} example rows</summary>
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead><tr>{shown.map((c) => <th key={c}>{c}</th>)}</tr></thead>
              <tbody>
                {t.examples.map((r, i) => (
                  <tr key={i}>{shown.map((c) => <td key={c} className="small">{r[c] === null ? "" : String(r[c])}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}

function Keep({ g }: { g: GuideSource }) {
  if (!g.tables.length) return <div className="card"><p className="muted">Nothing from this source is in the warehouse yet.</p></div>;
  return <>{g.tables.map((t) => <TableCard key={t.table} t={t} />)}
    <p className="caption">Read from the warehouse now; column meanings from the contract (worldmodel_contract/columns.py). Example rows are picked at random.</p></>;
}

function History({ g }: { g: GuideSource }) {
  if (!g.vintages.length) return <div className="card"><p className="muted">Not fetched yet.</p></div>;
  return (
    <div className="card">
      <div style={{ overflowX: "auto" }}>
        <table>
          <thead><tr><th>Fetched</th><th>Release</th><th className="num">Rows</th><th>From</th></tr></thead>
          <tbody>
            {g.vintages.map((v) => (
              <tr key={v.vintage}>
                <td className="nowrap">{v.retrieved_at.slice(0, 10)}<div className="small muted">{ago(v.retrieved_at)}</div></td>
                <td>{v.release}</td><td className="num">{Number(v.rows).toLocaleString("en")}</td>
                <td className="small muted" style={{ wordBreak: "break-all" }}>{v.origin.slice(0, 300)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="caption">The last 12 downloads. Data status has the refresh log with each run&apos;s errors.</p>
    </div>
  );
}
