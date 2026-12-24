"use client";

// Briefing > Big events: the events being checked now (big quakes, cyclones, floods, fires, eruptions),
// how many new things each has since you last looked, and a link into the event screen.
// With Settings > Big events > Browser notice on, the browser also shows a notice when a new event opens.

import Link from "next/link";
import { useEffect, useState } from "react";
import { useSettings } from "@/lib/settings";
import { ALERT_COLOUR, KIND_COLOUR, eventHref, newCount, rangeText, whenText } from "@/lib/bigevents";
import { maxarList, type MaxarEvent } from "@/lib/watches";
import { textIn } from "@/lib/look";

type Got = Awaited<ReturnType<typeof newCount>>;
const SEEN_KEY = "worldmodel.bigevents.notified";

export default function BigEventsCard() {
  const s = useSettings();
  const [got, setGot] = useState<Got | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const on = s.bigevents_on !== false;
  const [maxar, setMaxar] = useState<MaxarEvent[]>([]); // Maxar Open Data releases first seen in the last 30 days
  useEffect(() => {
    if (s.maxar_on === false) return;
    let live = true;
    maxarList().then((r) => live && setMaxar(r.rows.filter((m) => m.new))).catch(() => undefined);
    return () => { live = false; };
  }, [s.maxar_on]);
  useEffect(() => {
    if (!on) return;
    let live = true;
    newCount().then((g) => live && setGot(g)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [on]);
  useEffect(() => { if (got && s.bigevents_notify) notifyNew(got); }, [got, s.bigevents_notify]);
  if ((!on || (got && got.open === 0)) && !maxar.length) return null;
  return (
    <section className="card" aria-label="Big events" style={{ marginBottom: 16 }}>
      <div className="title-row" style={{ marginBottom: 4 }}>
        <h2 style={{ margin: 0 }}>Big events</h2>
        {got && <span className="muted small">{got.open} being checked · {got.new} new things since you looked</span>}
        <span className="spacer" />
        <Link href="/events?tab=big" className="small">All events</Link>
      </div>
      {err && <p className="small error">{err}</p>}
      {on && !got && !err && <p className="muted small">Loading…</p>}
      {got && (
        <ul className="plain" style={{ margin: 0, padding: 0, listStyle: "none" }}>
          {got.events.map((e) => (
            <li key={e.id} style={{ display: "flex", gap: 8, alignItems: "baseline", padding: "3px 0" }}>
              <i style={{ width: 10, height: 10, borderRadius: 5, display: "inline-block", background: KIND_COLOUR[e.kind] ?? "#475569", flex: "none" }} />
              <Link href={eventHref(e.id)}><b>{e.name}</b></Link>
              <span className="muted small">{e.kind_name} · {whenText(e.time).ago}</span>
              {e.alert && <span className="small" style={{ color: textIn(ALERT_COLOUR[e.alert]) }}>{e.alert} alert</span>}
              {e.deaths_likely && <span className="small">deaths likely {rangeText(e.deaths_likely)}</span>}
              <span className="spacer" />
              {e.new > 0 && <span className="news-chip" title="New since you last opened it">{e.new} new</span>}
            </li>
          ))}
        </ul>
      )}
      {maxar.length > 0 && (
        <p className="small" style={{ margin: "6px 0 0" }}>
          <b>New from Maxar/Vantor</b> (very sharp disaster pictures, free):{" "}
          {maxar.slice(0, 4).map((m, i) => (
            <span key={m.id}>{i ? "; " : ""}{m.centre ? <Link href={`/spotting?tab=thennow&lon=${m.centre[0]}&lat=${m.centre[1]}&z=14`}>{m.title}</Link> : m.title}
              {m.last ? <span className="muted"> ({m.first && m.first !== m.last ? `${m.first} to ` : ""}{m.last})</span> : null}</span>))}
          {maxar.length > 4 ? ` and ${maxar.length - 4} more` : ""}.
        </p>)}
    </section>
  );
}

// One notice per event, ever (kept in this browser); asks for permission the first time.
function notifyNew(got: Got) {
  if (typeof window === "undefined" || !("Notification" in window)) return;
  const kept = localStorage.getItem(SEEN_KEY);
  if (kept == null) { // the first time: the events already open (the back-fill) are not news
    localStorage.setItem(SEEN_KEY, JSON.stringify(got.events.map((e) => e.id)));
    if (Notification.permission === "default") Notification.requestPermission().catch(() => undefined);
    return;
  }
  let seen: string[] = [];
  try { seen = JSON.parse(kept); } catch { seen = []; }
  const fresh = got.events.filter((e) => !seen.includes(e.id));
  if (!fresh.length) return;
  const show = () => {
    for (const e of fresh.slice(0, 3)) new Notification(`New event: ${e.name}`, { body: `${e.kind_name} · ${whenText(e.time).ago}`, tag: e.id });
    localStorage.setItem(SEEN_KEY, JSON.stringify([...seen, ...fresh.map((e) => e.id)].slice(-200)));
  };
  if (Notification.permission === "granted") show();
  else if (Notification.permission === "default") Notification.requestPermission().then((p) => p === "granted" && show());
}
