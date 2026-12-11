"use client";

// Predictions > Where they disagree: open questions that several voices answer (the app, the IMF, OECD and
// World Bank, ViEWS, the New York Fed), furthest apart first, with the team's one best guess.
import { useEffect, useState } from "react";
import CallCard from "@/components/calls/CallCard";
import AiForecastPanel from "@/components/calls/AiForecast";
import { PlacePicker } from "@/components/calls/ComingUp";
import ScoreHelp, { TIPS } from "@/components/calls/ScoreHelp";
import { type Call, calls } from "@/lib/calls";

export default function Disagree() {
  const [place, setPlace] = useState("all");
  const [d, setD] = useState<{ calls: Call[]; names: Record<string, string> } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [ask, setAsk] = useState<Call | null>(null);
  useEffect(() => {
    let live = true;
    setD(null);
    calls.disagree({ place, limit: 30 }).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [place]);
  if (err) return <p className="error">{err}</p>;
  return (
    <>
      <div className="chips-row small"><PlacePicker place={place} setPlace={setPlace} /></div>
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{TIPS.team} Furthest apart first: when well-graded voices disagree,
        the question is genuinely open, and it is worth reading each one&apos;s reasons. A gap of 1 means the voices sit as far apart as the
        app&apos;s own likely range is wide.</p>
      {!d ? <p className="muted">Loading…</p> : !d.calls.length ? (
        <div className="card"><p>No open questions with more than one voice here yet. They come from the app&apos;s yearly forecasts set beside
          the IMF&apos;s, OECD&apos;s and World Bank&apos;s, the fighting model beside ViEWS, and recession odds beside the New York Fed&apos;s.</p></div>
      ) : <div className="call-grid">{d.calls.map((c) => <CallCard key={c.id} c={c} onAsk={setAsk} names={d.names} showTopic={`Gap ${c.disagree?.toFixed(1)}`} />)}</div>}
      <ScoreHelp only={["Team call", "Grades", "The simple guess"]} />
      {ask && <AiForecastPanel c={ask} onClose={() => setAsk(null)} />}
    </>
  );
}
