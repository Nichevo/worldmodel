"use client";

// Forecasts > Coming up: "Worth a look" (one card per topic), then every open call in four lanes by when
// it is due, most worth a look first (taking turns between models so one cannot fill a lane), one card per
// series (the later weeks folded in), each on the same card with its grade.
import Link from "next/link";
import { Fragment, useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import CallCard from "@/components/calls/CallCard";
import AiForecastPanel from "@/components/calls/AiForecast";
import ScoreHelp from "@/components/calls/ScoreHelp";
import CountryChoice from "@/components/CountryChoice";
import Flag from "@/components/Flag";
import { onWorking } from "@/lib/api";
import { type Call, callForAI, calls, type Coming } from "@/lib/calls";

export function PlacePicker({ place, setPlace }: { place: string; setPlace: (p: string) => void }) {
  const one = place !== "key" && place !== "all";
  return (
    <>
      <select value={one ? "one" : place} onChange={(e) => setPlace(e.target.value === "one" ? "NZL" : e.target.value)} aria-label="Places">
        <option value="key">Key countries</option><option value="all">Everywhere</option><option value="one">One country…</option>
      </select>
      {one && <CountryChoice value={place} onChange={setPlace} />}
    </>
  );
}

// The calls of a lane under one heading for each country, the country with the call most worth a look first.
function byPlace(cs: Call[]): [string, Call[]][] {
  const m = new Map<string, Call[]>();
  for (const c of cs) m.set(c.entity ?? "", [...(m.get(c.entity ?? "") ?? []), c]);
  return [...m];
}

export const WHO_OPTIONS: [string, string][] = [["", "Everyone"], ["app", "The app's models"], ["crowd", "Crowd sites"], ["expert", "Experts"], ["team", "Team calls"], ["ai", "AI (local)"], ["news", "Newsdesk"], ["you", "You"]];

export default function ComingUp() {
  const [place, setPlace] = useState("key");
  const [topic, setTopic] = useState("");
  const [who, setWho] = useState("");
  const [showWeak, setShowWeak] = useState<boolean | undefined>(undefined);
  const [all, setAll] = useState<Record<string, boolean>>({});
  const [d, setD] = useState<Coming | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ask, setAsk] = useState<Call | null>(null);
  const [working, setWorking] = useState<string | null>(null);
  useEffect(() => onWorking((url, note) => { if (url.includes("/calls/coming")) setWorking(note); }), []);
  useEffect(() => {
    let live = true;
    calls.coming({ place, topic: topic || undefined, who: who || undefined, hide_weak: showWeak === undefined ? undefined : String(!showWeak), per_lane: 200 })
      .then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [place, topic, who, showWeak]);
  if (err) return <p className="error">{err}</p>;
  const empty = d && d.lanes.every((l) => !l.total);
  return (
    <>
      <div className="chips-row small">
        <PlacePicker place={place} setPlace={setPlace} />
        <select value={topic} onChange={(e) => setTopic(e.target.value)} aria-label="Topic"><option value="">Every topic</option>
          {Object.entries(d?.topics ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <select value={who} onChange={(e) => setWho(e.target.value)} aria-label="Whose">{WHO_OPTIONS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        {d && (d.hidden_weak > 0 || showWeak) && (
          <label><input type="checkbox" checked={!!showWeak} onChange={(e) => setShowWeak(e.target.checked)} /> Show ones no better than a guess{!showWeak && ` (${d.hidden_weak} hidden)`}</label>
        )}
        {d && d.hidden_sure > 0 && <span className="muted" title="Crowd questions under 3% or over 97% that did not move 5 points this week">{d.hidden_sure} near-certain crowd questions hidden</span>}
        <span className="spacer" />
        {d && <AskButton title="Predictions: coming up" parts={() => [{ key: "data", kind: "data", label: "Open predictions",
          text: d.lanes.map((l) => `${l.label}:\n${l.calls.slice(0, 15).map((c) => callForAI(c, d.names).replace(/\n/g, " | ")).join("\n")}`).join("\n\n") }]} />}
      </div>
      {d?.updating && <p className="muted small">{d.updating}</p>}
      {!d ? <p className="muted">{working ?? "Loading…"}{working && <><br />The first list after an update or a new build can take several minutes; later ones show at once.</>}</p> : empty ? (
        <div className="card"><p>Nothing coming up{place !== "all" ? " for these places" : ""} yet. The app saves its own forecasts after each <code>refresh.bat</code>
          (Settings &gt; Forecasts: Keep and score each new forecast). <Link href="/predictions?tab=log">Add your own</Link>, or follow
          a <Link href="/crowd">crowd question</Link>.</p></div>
      ) : (
        <>
        {d.top?.length > 0 && (
          <section className="call-top" aria-label="Worth a look">
            <h3>Worth a look <span className="muted small">one per topic, due within two months</span></h3>
            <div className="call-top-row">
              {d.top.map((c) => <CallCard key={c.id} c={c} onAsk={setAsk} names={d.names} showTopic={d.topics[c.topic] ?? c.topic} />)}
            </div>
          </section>
        )}
        <div className="call-lanes">
          {d.lanes.map((l) => {
            const open = all[l.key];
            const shown = open ? l.calls : l.calls.slice(0, 8);
            return (
              <section key={l.key} className="call-lane" aria-label={l.label}>
                <h3>{l.label} <span className="muted small">{l.total.toLocaleString()}</span></h3>
                {!l.total && <p className="muted small">Nothing due.</p>}
                {byPlace(shown).map(([e, cs]) => {
                  const name = e === "world" ? "The world" : e ? d.names[e] ?? "" : "";
                  return (
                    <Fragment key={e}>
                      <h4 className="call-place">{e && e !== "world" ? <Flag id={e} /> : null}{name || "Several countries"}</h4>
                      {cs.map((c) => <CallCard key={c.id} c={c} onAsk={setAsk} names={d.names} under={name || undefined} />)}
                    </Fragment>
                  );
                })}
                {l.calls.length > shown.length && <button className="link small" onClick={() => setAll({ ...all, [l.key]: true })}>Show all {l.calls.length.toLocaleString()}</button>}
                {l.total > l.calls.length && open && <p className="muted small">The first {l.calls.length} of {l.total.toLocaleString()}; pick a country or topic to narrow.</p>}
              </section>
            );
          })}
        </div>
        </>
      )}
      <p className="caption">Most worth a look first: for the app&apos;s models, how far the call is from the usual; for crowd questions, how much
        the chance moved this week, else how open and how traded the question is. Models take turns (flu and RSV count as one), at most two
        cards each before others have had a go. Each series is one card, its later weeks folded in; a ladder of crowd questions (&quot;1 cut&quot;,
        &quot;2 cuts&quot;…) is one card. With Key countries, calls about the whole world and the few most notable fighting and coup calls
        elsewhere are shown too. The grey tick is the simple guess (the usual for the time of year, the last figure,
        the base rate); the blue tick is the call; the band is where it will likely land (8 times in 10). The badge is about the model or
        forecaster&apos;s past calls, not this call (which has not happened yet), and never its own confidence: <b>Good track record</b> beat
        the simple guess by 10% or more over 20 or more checked calls, <b>Mixed record</b> by less, <b>Short record</b> has fewer than 20
        checked. Hover a badge to see how many past calls it rests on. Every call is saved when it is made and checked on <Link href="/predictions?tab=back">Look back</Link>.
        A <b>Team call</b> (thicker edge) is one best guess from the voices that answer the same question, weighted by their records.</p>
      <ScoreHelp only={["The simple guess", "Grades", "Team call", "Inside the 80% range", "Corrected chances"]} />
      {ask && <AiForecastPanel c={ask} onClose={() => setAsk(null)} />}
    </>
  );
}
