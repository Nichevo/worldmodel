"use client";

// What Newsdesk, the separate news app, found with its own checks (Settings > Briefing):
// * Briefing: "From the news desk": alerts on its watched storylines and its Worth a look (early signs before big
//   stories, blind spots in home-country media, likely campaigns, new links between names, under-covered countries,
//   the quickest outlet).
// * Country page: its people and organisations most in the news, its finds, and what the news says is coming for it.
// * Forecasts > Release calendar: NewsComingUp, the dates, deadlines, threats and predictions named in the news.
// Each card hides itself when Newsdesk is off, not installed or has nothing.

import Link from "next/link";
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { api, type NewsdeskComing, type NewsdeskComingItem, type NewsdeskHighlight, type NewsdeskHighlights, type NewsdeskPeople } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { whenText } from "@/lib/bigevents";
import { useSettings } from "@/lib/settings";

export const FIND_COLOUR: Record<NewsdeskHighlight["kind"], string> = {
  signs: "#b7791f", blind: "#b42318", campaign: "#6b3fd1", link: "#0b7a75", under: "#1d2bd8", first: "#1a7f37" };
export const COMING_KIND: Record<NewsdeskComingItem["kind"], string> = {
  scheduled: "Scheduled", deadline: "Deadline", expiry: "Runs out", threat: "Threat", prediction: "Prediction" };
const ALERT_KIND = { jump: "Jumped", worse: "Turning worse", due: "Due soon" } as const;

const out = (href: string | null, text: string) => href ? <a href={href} target="_blank" rel="noreferrer">{text}</a> : <>{text}</>;

function dayText(i: NewsdeskComingItem): string {
  const f = (d: string) => new Date(`${d}T12:00:00`).toLocaleDateString("en-NZ", { day: "numeric", month: "short" });
  return `${i.approx ? "about " : ""}${f(i.day)}${i.day_to && i.day_to !== i.day ? ` to ${f(i.day_to)}` : ""}`;
}

function FindRow({ f }: { f: NewsdeskHighlight }) {
  return (
    <li style={{ borderLeft: `4px solid ${FIND_COLOUR[f.kind] ?? "#888"}`, padding: "2px 8px", listStyle: "none", marginBottom: 6 }}>
      <span className="small" style={{ color: FIND_COLOUR[f.kind], fontWeight: 700, textTransform: "uppercase", letterSpacing: ".03em" }}>{f.name}</span>
      <div className="small">{out(f.link, f.what)}</div>
    </li>
  );
}

function ComingRows({ items, entity }: { items: NewsdeskComingItem[]; entity?: string }) {
  return (
    <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
      {items.map((i, k) => (
        <li key={k}><b>{dayText(i)}</b> <span className="chip small">{COMING_KIND[i.kind]}</span> {out(i.link, i.what)}
          {i.by && <span className="muted"> · {i.by}</span>}
          {i.outlets ? <span className="muted"> · {i.outlets} outlet{i.outlets === 1 ? "" : "s"}</span> : null}
          {i.countries.filter((c) => c !== entity).slice(0, 4).map((c) => <Link key={c} href={`/entity/${c}`} className="chip small" style={{ marginLeft: 4 }}>{c}</Link>)}
        </li>))}
    </ul>
  );
}

export default function NewsdeskFinds({ entity, name }: { entity?: string; name?: string }) {
  const s = useSettings();
  const on = s.newsdesk_on !== false;
  const hlOn = on && s.newsdesk_highlights !== false;
  const upOn = on && s.newsdesk_upcoming !== false;
  const [h, setH] = useState<NewsdeskHighlights | null>(null);
  const [c, setC] = useState<NewsdeskComing | null>(null);
  const [pp, setPp] = useState<NewsdeskPeople | null>(null);
  useEffect(() => {
    let live = true;
    if (on && entity) api.newsdeskPeople(entity).then((x) => live && setPp(x)).catch(() => live && setPp(null));
    else setPp(null);
    if (hlOn) api.newsdeskHighlights(entity).then((x) => live && setH(x)).catch(() => live && setH(null));
    else setH(null);
    if (upOn) api.newsdeskComing(entity).then((x) => live && setC(x)).catch(() => live && setC(null));
    else setC(null);
    return () => { live = false; };
  }, [entity, on, hlOn, upOn]);
  const finds = h?.ok ? h.items : [];
  const alerts = !entity && c?.ok ? c.alerts : [];
  const coming = entity && c?.ok ? c.items.slice(0, 8) : [];
  const people = entity && pp?.ok ? pp.people : [];
  if (!finds.length && !alerts.length && !coming.length && !people.length) return null;
  const home = h?.home ?? c?.home ?? null;
  const made = whenText(h?.made_at ?? c?.made_at ?? null);
  const title = "From the news desk";
  return (
    <section className="card" id={entity ? "newsdesk-finds" : undefined} aria-label={title} style={entity ? undefined : { marginBottom: 16 }}>
      <div className="title-row" style={{ marginBottom: 4 }}>
        <h2 style={{ margin: 0 }}>{title}</h2>
        <span className="muted small">what Newsdesk&apos;s own checks found{made.ago ? `, ${made.ago}` : ""}</span>
        <CardAsk onAsk={() => openAsk({ title: entity ? `From the news desk: ${name ?? entity}` : title, entity, parts: [
          { key: "finds", kind: "notes", label: "Newsdesk's finds (its own checks of the news)", text: finds.map((f) => `${f.name}: ${f.what}`).join("\n") || "none" },
          { key: "alerts", kind: "notes", label: "Alerts on watched storylines", text: alerts.map((a) => `${a.title}: ${a.what}`).join("\n") || "none" },
          { key: "coming", kind: "notes", label: "Coming up, named in the news", text: coming.map((i) => `${i.day} ${COMING_KIND[i.kind]}: ${i.what}`).join("\n") || "none" },
          { key: "people", kind: "notes", label: "People and organisations most in the news", text: people.map((p) => `${p.name}${p.who ? ` (${p.who})` : ""}: ${p.articles ?? 0} articles`).join("\n") || "none" }] })} />
        {home && <a href={`${home}/worth`} className="small" target="_blank" rel="noreferrer">Open in Newsdesk →</a>}
      </div>
      {alerts.length > 0 && (
        <div style={{ border: "1px solid #b42318", background: "#fdf3f2", borderRadius: 8, padding: "6px 10px", marginBottom: 8 }}>
          <b className="small" style={{ color: "#b42318" }}>Alerts on watched storylines</b>
          <ul className="small" style={{ margin: "2px 0 0", paddingLeft: 18 }}>
            {alerts.slice(0, 6).map((a, k) => <li key={k}><b>{ALERT_KIND[a.kind]}</b> · {out(a.link, a.title)}: {a.what}{a.at ? <span className="muted"> · {whenText(a.at).ago}</span> : null}</li>)}
          </ul>
        </div>
      )}
      {people.length > 0 && <><h4 style={{ margin: "4px 0" }}>People in the news, last 7 days</h4>
        <ul className="small" style={{ margin: "0 0 8px", paddingLeft: 18 }}>{people.map((p) => (
          <li key={p.id}>{out(p.link, p.name)}{p.who && <span className="muted"> · {p.who}</span>}{p.articles != null && <span className="muted"> · {p.articles} articles</span>}</li>))}</ul></>}
      {finds.length > 0 && <ul style={{ margin: 0, padding: 0, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: "0 12px" }}>
        {finds.slice(0, entity ? 6 : 12).map((f, k) => <FindRow key={k} f={f} />)}</ul>}
      {coming.length > 0 && <><h4 style={{ margin: "8px 0 4px" }}>Coming up, named in the news</h4><ComingRows items={coming} entity={entity} /></>}
      <p className="caption">From Newsdesk, the separate news app: found by its own checks of many outlets, not confirmed. Settings &gt; Briefing can turn these off.</p>
    </section>
  );
}

/** Forecasts > Release calendar: what the news says is coming in the same window, marked as from the news. */
export function NewsComingUp({ ahead, countries }: { ahead: number; countries: string[] }) {
  const s = useSettings();
  const on = s.newsdesk_on !== false && s.newsdesk_upcoming !== false;
  const [c, setC] = useState<NewsdeskComing | null>(null);
  const [mine, setMine] = useState(false);
  useEffect(() => {
    let live = true;
    if (on) api.newsdeskComing().then((x) => live && setC(x)).catch(() => live && setC(null));
    return () => { live = false; };
  }, [on]);
  if (!on || !c?.ok) return null;
  const last = new Date(Date.now() + ahead * 86_400_000).toISOString().slice(0, 10);
  const items = c.items.filter((i) => i.day <= last && (!mine || i.countries.some((x) => countries.includes(x))));
  if (!c.items.length) return null;
  return (
    <div className="card" style={{ marginTop: 12 }}>
      <div className="card-head"><h3>From the news</h3>
        <label className="small" style={{ marginLeft: 12 }}><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> only the countries picked above</label></div>
      {items.length ? <ComingRows items={items} /> : <p className="muted small">Nothing named in the news for this window.</p>}
      <p className="caption">Dates, deadlines, things running out, threats and predictions that Newsdesk&apos;s local model read in the news (next 30 days at most), with how many outlets say each. Not official schedules: a threat or a prediction may not happen.</p>
    </div>
  );
}
