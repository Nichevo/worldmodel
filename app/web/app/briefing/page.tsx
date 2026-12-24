"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useState, type MouseEvent } from "react";
import AskButton from "@/components/AskButton";
import { FullLine, ShortLine } from "@/components/briefing/lines";
import { RefreshDetail, RefreshLine, useRefreshStatus } from "@/components/briefing/RefreshStatus";
import useBlocks, { LANES, type Block, type LaneId } from "@/components/briefing/useBlocks";
import { CardGuard } from "@/components/Grid";
import WeekDigest from "@/components/WeekDigest";
import { api, type Briefing } from "@/lib/api";
import { BRIEFING_SEEN } from "@/lib/briefing";
import { clock, dayText, timeText } from "@/lib/format";
import { saveSettings, useSettings } from "@/lib/settings";
import { openView, useTab } from "@/lib/tab";
import { useTabName } from "@/lib/tabname";
import { news as whatsNew } from "@/lib/whatsnew";

// The Briefing: what is new, in four lanes on one screen. Happening (stories, big events, CrisisWatch), Found (figures,
// records, finds), Coming up (dates, forecasts) and Yours. A block shows its first few lines; "All" opens the whole of it
// (?show=) beside a list of every block. Which blocks show, and how many lines, is kept in Settings (Choose blocks).
const DAYS: [number, string][] = [[1, "Today"], [7, "7 days"], [30, "30 days"]];
const LINES = [3, 5, 8];
const IDS = ["stories", "big", "crisiswatch", "reported", "other", "headlines", "advice", "wiki", "figures", "records", "space", "finds", "desk", "dates", "expects", "went",
  "crowd", "moves", "alerts", "storylines", "countries", "day", "kept", "boards"] as const;
const showing = (id: string) => (id === "front" ? "/briefing" : `/briefing?show=${id}`);

export default function BriefingPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><BriefingView /></Suspense>;
}

function BriefingView() {
  const s = useSettings();
  const path = usePathname();
  const [show, setShow] = useTab<string>(["front", ...IDS], "front", "show");
  const [b, setB] = useState<Briefing | null>(null);
  const [days, setDays] = useState<number | null>(null);
  // "Since your last visit": the lanes look back to your previous visit (Settings > Briefing). The visit is noted once per
  // page load; visits within half an hour count as the same visit.
  const [visit, setVisit] = useState<{ previous: string | null } | null>(null);
  const [sinceVisit, setSinceVisit] = useState<boolean | null>(null);
  useEffect(() => {
    whatsNew.visit().then((v) => setVisit({ previous: v.previous })).catch(() => setVisit({ previous: null }));
  }, []);
  const visitOn = sinceVisit ?? s.briefing_since_visit !== false;
  const visitDays = visit?.previous
    ? Math.min(90, Math.max(1, Math.ceil((Date.now() - new Date(visit.previous).getTime()) / 86_400_000))) : 7;
  useEffect(() => {
    if (visit && visitOn && days == null) setDays(visitDays);
  }, [visit, visitOn]); // eslint-disable-line react-hooks/exhaustive-deps
  const [week, setWeek] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [step, setStep] = useState<string | null>(null);
  const [panel, setPanel] = useState<"night" | "choose" | null>(null);
  const [lane, setLane] = useState<LaneId>("happening"); // the lane open on a phone
  const status = useRefreshStatus();
  const load = (d: number | null) => api.briefing(d ?? undefined).then((x) => { setB(x); setError(null); return x; })
    .catch((e) => setError(String(e.message || e)));
  useEffect(() => {
    if (visitOn && days == null) return; // the last visit is not known yet
    load(days).then((x) => {
      if (!x) return;
      try { window.localStorage.setItem(BRIEFING_SEEN, x.build_id); } catch { /* storage blocked */ }
    });
  }, [days, visitOn]); // eslint-disable-line react-hooks/exhaustive-deps
  // Fetch the news (forced: even if it is not due), wait for it, look again for finds, reload the lanes.
  // The fetch runs in the background (GDELT alone takes a minute or more): ask every 5 s whether it
  // has finished, for up to 3 minutes, then reload the lanes once.
  const refresh = (force: boolean) => {
    if (step) return;
    setStep("Fetching the news…");
    let tries = 0;
    const finish = async () => {
      if (force) { setStep("Looking again for finds…"); await api.discoverRescan().catch(() => undefined); }
      setStep("Reloading…");
      await load(days);
      setStep(null);
    };
    const poll = () => api.newsFetch().then((st) => {
      if (st.running && ++tries < 36) setTimeout(poll, 5000);
      else finish();
    }).catch(() => finish());
    api.newsFetch(force).then(() => setTimeout(poll, 5000)).catch(() => finish());
  };
  // News is fetched when it is due (Settings > Discover: how often), then the lanes reload.
  useEffect(() => { if (b?.news_due) refresh(false); }, [b?.news_due]); // eslint-disable-line react-hooks/exhaustive-deps

  const { blocks, since } = useBlocks(b, error, visitOn ? undefined : (days ?? s.briefing_days), visit != null);
  const off = (s.briefing_blocks_hidden ?? "").split(",").filter(Boolean);
  const lines = LINES.includes(s.briefing_lines) ? s.briefing_lines : 3;
  const flip = (id: string) => saveSettings({ briefing_blocks_hidden: (off.includes(id) ? off.filter((x) => x !== id) : [...off, id]).join(",") });
  const open = (e: MouseEvent, id: string) => { if (openView(e, path, showing(id), () => { window.history.pushState(null, "", showing(id)); setShow(id); })) { setPanel(null); window.scrollTo(0, 0); } };
  const cur = blocks.find((x) => x.id === show);
  useTabName(cur?.title);
  const since_ = visit?.previous ? new Date(visit.previous) : null;
  const seg = (label: string, on: boolean, press: () => void, title?: string) => <button key={label} className={on ? "on" : ""} aria-pressed={on} title={title} onClick={press}>{label}</button>;
  return (
    <div className="briefing">
      <div className="title-row">
        <h1>Briefing</h1>
        <span className="muted">{new Date().toLocaleDateString("en-NZ", { weekday: "long", day: "numeric", month: "long" })}</span>
        <div className="seg" role="group" aria-label="How far back">
          {seg(since_ ? `Since ${sinceWords(since_)}` : "Since last visit", !week && visitOn, () => { setWeek(false); setSinceVisit(true); setDays(visitDays); },
            since_ ? `Your last visit: ${timeText(since_)}` : "No earlier visit noted yet: the last 7 days")}
          {DAYS.map(([d, label]) => seg(label, !week && !visitOn && (days ?? s.briefing_days) === d, () => { setWeek(false); setSinceVisit(false); setDays(d); }))}
          {seg("Week", week, () => setWeek(true), "The weekly digest: one Monday-to-Sunday week, kept")}
        </div>
        <span className="spacer" />
        <RefreshLine {...status} open={panel === "night"} onPress={() => setPanel(panel === "night" ? null : "night")} />
        <button className="small" disabled={!!step} onClick={() => refresh(true)} role="status"
          title="Fetch the news now, look again for finds, and reload. Figures from the sources still come from refresh.bat.">{step ?? "Fetch the news now"}</button>
        {!week && <button className="small" aria-expanded={panel === "choose"} onClick={() => setPanel(panel === "choose" ? null : "choose")}>Choose blocks</button>}
      </div>
      {panel === "night" && <RefreshDetail {...status} broke={since?.broke ?? []} />}
      {panel === "choose" && !week && (
        <div className="brief-panel">
          <div className="brief-choose-top"><b>What the front page shows</b><span className="ink-2">A block you switch off keeps its place in the full list.</span>
            <span className="ink-2">Lines in each block</span>
            <div className="seg" role="group" aria-label="Lines in each block">{LINES.map((n) => seg(String(n), lines === n, () => saveSettings({ briefing_lines: n })))}</div></div>
          <div className="brief-choose">{LANES.map(([id, label]) => (
            <fieldset key={id}><legend>{label}</legend>{blocks.filter((x) => x.lane === id).map((x) => (
              <label key={x.id}><input type="checkbox" checked={!off.includes(x.id)} onChange={() => flip(x.id)} />{x.title}</label>))}</fieldset>))}</div>
          <p className="caption">How far back, watch words and which page the app opens on are in <Link href="/settings#briefing">Settings</Link>.</p>
        </div>)}
      {error && b && <p className="error small">{error}</p>}
      {week ? <WeekDigest /> : cur ? <Whole blocks={blocks} cur={cur} open={open} /> : <>
        <div className="seg brief-lane-tabs" role="group" aria-label="Lane">{LANES.map(([id, label]) => seg(label, lane === id, () => setLane(id)))}</div>
        <div className="brief-lanes">
          {LANES.map(([id, label]) => <CardGuard key={id}><Lane label={label} here={lane === id} blocks={blocks.filter((x) => x.lane === id && !off.includes(x.id))} lines={lines} open={open} /></CardGuard>)}
        </div></>}
    </div>
  );
}

// "Tuesday 8:05 pm" within a week, else "12 Dec".
const sinceWords = (d: Date) => (Date.now() - d.getTime() < 6 * 86_400_000 ? `${d.toLocaleDateString("en-NZ", { weekday: "long" })} ${clock(d)}` : dayText(d, { year: "auto" }));

const wordsOf = (x: Block) => (x.lines ?? []).map((l) => [l.lead, l.title, l.meta, l.right, l.detail].filter(Boolean).join(", ")).join("\n") || "none";
type Open = (e: MouseEvent, id: string) => void;

function Lane({ label, blocks, lines, open, here }: { label: string; blocks: Block[]; lines: number; open: Open; here: boolean }) {
  const main = blocks.filter((x) => x.first > 0), rows = blocks.filter((x) => x.first === 0 && (x.lines === null || x.lines.length || x.error || x.id === "boards"));
  return (
    <section className={`card brief-lane${here ? " here" : ""}`} aria-label={label}>
      <div className="brief-lane-head"><h2>{label}</h2>
        <AskButton title={`Briefing: ${label}`} parts={() => blocks.filter((x) => x.lines?.length).map((x) => ({ key: x.id, kind: "data", label: x.title, text: wordsOf(x) }))} /></div>
      {main.map((x) => {
        const all = x.front ?? x.lines ?? [], take = x.fixed || lines === 3 ? x.first : Math.max(x.first, lines);
        return (
          <div key={x.id} className="brief-block">
            <div className="brief-block-head"><h3>{x.title}</h3>
              {x.change ? <Link href={x.change.href}>{x.change.label}</Link> : !!x.lines?.length && <Link href={showing(x.id)} onClick={(e) => open(e, x.id)}>All {x.n}</Link>}</div>
            {x.bar && <Bar {...x.bar} />}
            {x.lines === null ? <p className="muted small">Loading…</p> : x.error && !all.length ? <p className="muted small">Not available: {x.error}</p>
              : !all.length ? <p className="muted small">Nothing new.</p> : <ul>{all.slice(0, take).map((l) => <ShortLine key={l.key} l={l} quiet={x.quiet} />)}</ul>}
          </div>);
      })}
      {rows.length > 0 && <div className="brief-more">{rows.map((x) => <Link key={x.id} href={showing(x.id)} onClick={(e) => open(e, x.id)}><span>{x.title}</span><span className="brief-more-all">{x.lines === null ? "…" : x.lines.length ? `All ${x.n}` : "Open"}</span></Link>)}</div>}
      {!blocks.length && <p className="muted small">Every block of this lane is switched off (Choose blocks).</p>}
    </section>
  );
}

const Bar = ({ right, wrong, waiting }: { right: number; wrong: number; waiting: number }) => (
  <div className="brief-bar" role="img" aria-label={`${right} right, ${wrong} wrong, ${waiting} waiting`}>
    {right > 0 && <span className="right" style={{ flex: right }} />}{wrong > 0 && <span className="wrong" style={{ flex: wrong }} />}{waiting > 0 && <span style={{ flex: waiting }} />}
  </div>);

// One block in full, beside the list of every block (the ones off the front page too).
function Whole({ blocks, cur, open }: { blocks: Block[]; cur: Block; open: Open }) {
  const link = (id: string, label: string, n?: number | string) => (
    <Link key={id} href={showing(id)} className={id === cur.id ? "on" : ""} aria-current={id === cur.id ? "page" : undefined} onClick={(e) => open(e, id)}>
      <span>{label}</span>{n !== undefined && n !== "" && <span className="brief-count">{n}</span>}</Link>);
  return (
    <div className="side-tabs">
      <nav className="side-tabs-list brief-list" aria-label="Everything in the Briefing">
        <div className="side-tabs-group"><Link href="/briefing" className="brief-home" onClick={(e) => open(e, "front")}>Front page</Link></div>
        {LANES.map(([id, label]) => <div key={id} className="side-tabs-group" role="group" aria-label={label}><div className="side-tabs-head">{label}</div>
          {blocks.filter((x) => x.lane === id).map((x) => link(x.id, x.title, x.n))}</div>)}
      </nav>
      <section className="side-tabs-main brief-whole" aria-label={cur.title}>
        <div className="title-row"><h2>{cur.title}</h2>
          <AskButton title={`Briefing: ${cur.title}`} parts={() => [{ key: cur.id, kind: "data", label: cur.title, text: wordsOf(cur) }]} />
          <span className="spacer" />
          {cur.more && (cur.more.href.startsWith("http") ? <a className="small" href={cur.more.href} target="_blank" rel="noreferrer">{cur.more.label}</a> : <Link className="small" href={cur.more.href}>{cur.more.label}</Link>)}</div>
        <p className="ink-2">{cur.about}</p>
        {cur.bar && <Bar {...cur.bar} />}
        {cur.error && <p className="error small">{cur.error}</p>}
        {cur.lines === null ? <p className="muted">Loading…</p> : cur.lines.length ? <CardGuard><ul>{cur.lines.map((l) => <FullLine key={l.key} l={l} block={cur.title} />)}</ul></CardGuard> : <p className="muted">Nothing here just now.</p>}
      </section>
    </div>
  );
}
