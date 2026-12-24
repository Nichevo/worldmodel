"use client";

import { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import Fold from "@/components/Fold";
import Grid from "@/components/Grid";
import { researchApi, KIND_TAG, type Library, type LibraryStudy } from "@/lib/research";
import { dayText } from "@/lib/format";

// The research library: every study the app's research notes cite, what it found, where in the app it is used,
// and whether it agrees with what that place shows. The monthly OpenAlex check adds citation counts, newer free
// copies and dead links when Settings has it on.
const SAYS: Record<string, { word: string; cls: string }> = {
  supports: { word: "Agrees", cls: "ok" }, mixed: { word: "Mixed", cls: "warn" }, against: { word: "Disagrees", cls: "bad" },
};

function matches(s: LibraryStudy, words: string): boolean {
  if (!words) return true;
  const text = [s.who, s.title, s.where, s.finding, s.numbers, s.covers, s.caveat, String(s.year),
    ...s.used.flatMap((u) => [u.claim, ...u.places.map((p) => p.label)])].join(" ").toLowerCase();
  return words.split(/\s+/).every((w) => text.includes(w));
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><ResearchPage /></Suspense>;
}

function ResearchPage() {
  const params = useSearchParams();
  const claim = params.get("claim") ?? "";
  const [lib, setLib] = useState<Library | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [area, setArea] = useState("");
  const [kind, setKind] = useState("");
  const [against, setAgainst] = useState(false);
  const [freeOnly, setFreeOnly] = useState(false);
  useEffect(() => { researchApi.library().then(setLib).catch((e) => setErr(String(e?.message ?? e))); }, []);

  const kinds = useMemo(() => [...new Set((lib?.studies ?? []).map((s) => s.kind || "paper"))].sort(), [lib]);
  const words = q.trim().toLowerCase();
  const shown = useMemo(() => (lib?.studies ?? []).filter((s) =>
    (!claim || s.used.some((u) => u.key === claim || u.places.some((p) => p.key === claim)))
    && (!area || s.area === area) && (!kind || (s.kind || "paper") === kind)
    && (!against || s.used.some((u) => u.says !== "supports"))
    && (!freeOnly || s.free || !!s.check?.oa_url)
    && matches(s, words)), [lib, claim, area, kind, against, freeOnly, words]);
  const claimText = claim ? lib?.studies.flatMap((s) => s.used).find((u) => u.key === claim || u.places.some((p) => p.key === claim))?.claim : "";

  const few = shown.length <= 6; // a search or one note's studies: open at once
  if (err) return <Grid><h1>Research library</h1><p className="bad">Could not load the research library: {err}</p></Grid>;
  if (!lib) return <Grid><h1>Research library</h1><p className="muted">Loading…</p></Grid>;
  if (lib.off) return (
    <div className="grid"><h1>Research library</h1>
      <p className="muted">Research links are off in <a href="/settings#pressures">Settings</a>, so the library is hidden.</p></div>
  );
  return (
    <Grid>
      <div className="title-row">
        <h1>Research library</h1>
        <span className="muted small">{lib.studies.length} studies behind {lib.claims} notes in {lib.places} places in the app</span>
      </div>
      <p className="small ink-2" style={{ maxWidth: 820 }}>
        Each study is a paper, book or report that a research note in the app cites, with what it found and where we use it.
        Studies that disagree with what a page shows are kept and marked, so you can weigh both sides. Press a line for more. Books are not peer-reviewed and say so.
        {lib.checked ? ` Links, citation counts and free copies last checked with OpenAlex on ${dayText(lib.checked)}.` : " Citation counts appear after the first monthly link check."}
        {lib.note ? ` ${lib.note}` : ""}
      </p>
      {claim && (
        <div className="card">
          <b>Studies for one note:</b> {claimText || claim} <a href="/research" className="small">Show all studies</a>
        </div>
      )}
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "center" }}>
        <input type="search" placeholder="Find a study, author, finding or page" value={q} onChange={(e) => setQ(e.target.value)}
          aria-label="Find a study" style={{ minWidth: 280 }} />
        <select value={area} onChange={(e) => setArea(e.target.value)} aria-label="Area">
          <option value="">All areas</option>
          {lib.areas.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
        <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind">
          <option value="">All kinds</option>
          {kinds.map((k) => <option key={k} value={k}>{KIND_TAG[k] ?? k}</option>)}
        </select>
        <label className="small"><input type="checkbox" checked={against} onChange={(e) => setAgainst(e.target.checked)} /> Disagrees or mixed on something we show</label>
        <label className="small"><input type="checkbox" checked={freeOnly} onChange={(e) => setFreeOnly(e.target.checked)} /> Free to read</label>
        <span className="muted small">{shown.length} shown</span>
      </div>
      {(area ? [area] : lib.areas).map((a) => {
        const list = shown.filter((s) => s.area === a);
        if (!list.length) return null;
        return (
          <div className="card" key={a}>
            <h3>{a} <span className="muted small">{list.length}</span></h3>
            {list.map((s) => <StudyRow key={`${s.id} ${few}`} s={s} open={few} />)}
          </div>
        );
      })}
      {!shown.length && <p className="muted">No study matches these filters.</p>}
    </Grid>
  );
}

function StudyRow({ s, open }: { s: LibraryStudy; open: boolean }) {
  const free = s.check?.oa_url || (s.free ? s.url : null);
  const worst = s.used.some((u) => u.says === "against") ? "against" : s.used.some((u) => u.says === "mixed") ? "mixed" : "";
  return (
    <Fold id={s.id} start={open} className="study"
      head={<><b className="who">{s.who} ({s.year})</b><span className="grow small">{s.finding || s.title}</span></>}
      side={<>{worst && <span className={`small ${SAYS[worst].cls}`}>{SAYS[worst].word}</span>}
        {free ? <a className="small" href={free} target="_blank" rel="noreferrer">Free to read</a> : <span className="small muted">Paywalled</span>}</>}>
      <p>
        <a href={s.url} target="_blank" rel="noreferrer">{s.title}</a>{s.where ? <span className="muted">, {s.where}</span> : null}
        {s.kind && s.kind !== "paper" ? <span className="tag small" style={{ marginLeft: 6 }}>{KIND_TAG[s.kind] ?? s.kind}{s.kind === "book" ? ", not peer-reviewed" : ""}</span> : null}
        {s.check?.cited_by != null ? <span className="small muted"> · cited {s.check.cited_by.toLocaleString()} times</span> : null}
        {s.check?.broken ? <span className="small bad"> · link did not open at the last check</span> : null}
      </p>
      {s.finding && <p className="small">{s.finding}</p>}
      {s.numbers && <p className="small ink-2">Key numbers: {s.numbers}</p>}
      {(s.covers || s.caveat) && (
        <p className="small muted">{s.covers ? `Covers: ${s.covers}. ` : ""}{s.caveat ? `Caveat: ${s.caveat}` : ""}</p>
      )}
      {s.used.length > 0 && (
        <ul className="small" style={{ paddingLeft: 18 }}>
          {s.used.map((u) => (
            <li key={u.key}>
              <span className={SAYS[u.says]?.cls}>{SAYS[u.says]?.word ?? u.says}</span>: {u.claim}{" "}
              <span className="muted">Used on {u.places.filter((p, i) => u.places.findIndex((x) => x.label === p.label) === i).map((p, i) => (
                <span key={p.key}>{i ? ", " : ""}{p.href ? <a href={p.href}>{p.label}</a> : p.label}</span>))}</span>
            </li>
          ))}
        </ul>
      )}
    </Fold>
  );
}
