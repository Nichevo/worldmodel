"use client";

// Stories from Newsdesk, the separate news app on this PC (Settings > Briefing: Newsdesk).
// Briefing: its top stories of the last three days. Country page: the stories naming that country.
// Each story shows how many outlets and languages carry it, Newsdesk's 0-100 score, the countries
// it names and a link to the story's page in Newsdesk.

import Link from "next/link";
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { api, type NewsdeskStories, type NewsdeskStory } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { whenText } from "@/lib/bigevents";
import { useSettings } from "@/lib/settings";

function sides(st: NewsdeskStory): string | null {
  const l = st.leaning?.lean;
  if (!l) return null;
  const n = (k: string) => l[k] ?? 0;
  if (n("left") + n("centre") + n("right") === 0) return null;
  return `left ${n("left")} · centre ${n("centre")} · right ${n("right")}`;
}

export default function NewsdeskCard({ entity, name, limit = 8 }: { entity?: string; name?: string; limit?: number }) {
  const s = useSettings();
  const on = s.newsdesk_on !== false;
  const [d, setD] = useState<NewsdeskStories | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!on) return;
    let live = true;
    (entity ? api.newsdeskAbout(entity, limit) : api.newsdeskTop(limit))
      .then((r) => live && setD(r)).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [entity, limit, on]);
  if (!on || failed || !d) return null;
  if (entity && !d.stories.length) return null; // a country page only shows the card when there is news
  const title = entity ? "In the news" : "Top stories";
  const made = whenText(d.made_at);
  return (
    <section className="card" id={entity ? "newsdesk" : undefined} aria-label={title} style={entity ? undefined : { marginBottom: 16 }}>
      <div className="title-row" style={{ marginBottom: 4 }}>
        <h2 style={{ margin: 0 }}>{title}</h2>
        {d.ok && <span className="muted small">from Newsdesk{made.ago ? `, ${made.ago}` : ""}</span>}
        {d.stories.length > 0 && <CardAsk onAsk={() => openAsk({ title: entity ? `In the news: ${name ?? entity}` : "Top stories", entity,
          parts: [{ key: "newsdesk", kind: "notes", label: "News stories grouped by Newsdesk (outlets and languages carrying each, score 0-100)",
            text: d.stories.map((st) => `${st.title} (${st.outlets ?? 0} outlets, ${st.languages ?? 0} languages, score ${st.score ?? "?"}${st.countries?.length ? `; ${st.countries.join(", ")}` : ""})`).join("\n") }] })} />}
        {d.home && <a href={entity ? `${d.home}/stories?country=${encodeURIComponent(entity)}` : `${d.home}/stories`} className="small" target="_blank" rel="noreferrer">Open in Newsdesk →</a>}
      </div>
      {!d.ok && <p className="small muted">{d.error ?? "Newsdesk has no summary yet."} <Link href="/settings#briefing">Settings</Link></p>}
      {d.ok && !d.stories.length && <p className="small muted">No stories carried by two or more outlets in the last three days yet.</p>}
      {d.stories.length > 0 && (
        <ol className="newsdesk-list">
          {d.stories.map((st) => {
            const when = whenText(st.last_seen);
            const lean = sides(st);
            return (
              <li key={st.id}>
                <div>
                  {st.link ? <a href={st.link} target="_blank" rel="noreferrer">{st.title}</a> : st.title}
                  {st.market_moving && <span className="chip small" title="Newsdesk found market words or listed companies in this story" style={{ marginLeft: 6 }}>markets</span>}
                </div>
                <div className="small muted">
                  {st.outlets ?? 0} outlets · {st.languages ?? 0} language{st.languages === 1 ? "" : "s"}
                  {st.score != null && <> · score {Math.round(st.score)}</>}
                  {lean && <> · {lean}</>}
                  {when.ago && <> · last {when.ago}</>}
                  {(st.countries ?? []).filter((c) => c !== entity).slice(0, 6).map((c) => (
                    <Link key={c} href={`/entity/${c}`} className="chip small" style={{ marginLeft: 6 }}>{c}</Link>
                  ))}
                </div>
                {st.outlet_names?.length ? <div className="small muted">{st.outlet_names.slice(0, 6).join(", ")}{st.outlet_names.length > 6 ? " …" : ""}</div> : null}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
