"use client";

// The Briefing's one shape for everything it shows: a line, short on the front page and in full in its block's own list.
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { BriefSpark } from "@/components/BriefCard";
import Flag from "@/components/Flag";
import { openAsk, toast } from "@/lib/ai";
import { api, type Find, type Tone } from "@/lib/api";
import { useEntityNames } from "@/lib/flags";
import { useSettings } from "@/lib/settings";

export type Line = {
  key: string; title: string;
  entity?: string | null; // its flag stands in front
  href?: string | null; // a page of the app
  url?: string | null; // the source, on the web
  open?: () => void; // opens something on this page instead
  meta?: string; right?: string; tag?: string; lead?: string; // lead: a date in front
  detail?: string; source?: string; entities?: string[];
  chart?: Find["chart"]; tone?: Tone;
  actions?: ReactNode; // buttons of its own in the full list
};

// The flag stands inside the link or button: beside a button, a long title drops to the line below its flag.
function Title({ l }: { l: Line }) {
  const words = <>{l.entity && <Who id={l.entity} />}{l.title}</>;
  if (l.open) return <button className="link brief-line-open" onClick={l.open}>{words}</button>;
  if (l.href) return <Link href={l.href}>{words}</Link>;
  if (l.url) return <a href={l.url} target="_blank" rel="noreferrer">{words}</a>;
  return words;
}

// The country a line is about: its flag, or its name where flags are switched off (a screen reader always gets the name).
function Who({ id }: { id: string }) {
  const { flags_on } = useSettings();
  const name = useEntityNames();
  return flags_on ? <><Flag id={id} size={16} /><span className="sr-only">{name(id)}: </span></> : <>{name(id)}: </>;
}

export function ShortLine({ l, quiet }: { l: Line; quiet?: boolean }) {
  return (
    <li className="brief-line">
      {l.lead && <span className="brief-line-lead">{l.lead}</span>}
      <div className="brief-line-text">
        <div><Title l={l} />{l.tag && <span className="brief-tag">{l.tag}</span>}</div>
        {l.meta && <div className="brief-line-meta">{l.meta}</div>}
      </div>
      {l.right && <span className={`brief-line-right${quiet ? " quiet" : ""}`}>{l.right}</span>}
    </li>
  );
}

export function FullLine({ l, block }: { l: Line; block: string }) {
  const s = useSettings();
  const name = useEntityNames();
  const [kept, setKept] = useState(false);
  const who = l.entities ?? (l.entity ? [l.entity] : []);
  const said = [l.title, [l.lead, l.meta, l.right].filter(Boolean).join(", "), l.detail].filter(Boolean).join("\n\n");
  const keep = () => {
    api.addHighlight({ kind: "text", title: l.title, text: said, page_url: l.href ?? l.url ?? "/briefing", page_title: `Briefing: ${block}`, entities: who, tags: ["briefing"] })
      .then(() => { setKept(true); toast("Kept in Highlights"); }).catch((e) => toast(`Not kept: ${e.message || e}`));
  };
  const country = l.entity ? name(l.entity) : "", meta = [country && !`${l.title} ${l.meta}`.includes(country) ? country : "", l.meta].filter(Boolean).join(". ");
  const spark = l.chart?.series?.[0];
  return (
    <li className="brief-full">
      {l.lead && <span className="brief-line-lead">{l.lead}</span>}
      <div className="brief-line-text">
        <div className="brief-full-title"><Title l={l} />{l.tag && <span className="brief-tag">{l.tag}</span>}</div>
        {meta && <div className="brief-line-meta">{meta}</div>}
        {spark && <div className="brief-full-spark"><BriefSpark pts={spark.points} mark={l.chart?.mark ?? []} tone={l.tone ?? "neutral"} /></div>}
        {l.detail && <p>{l.detail}</p>}
        <div className="chips-row small">
          {l.url && <a href={l.url} target="_blank" rel="noreferrer">{l.source ? `Source: ${l.source}` : "Source"}</a>}
          {!l.url && l.source && <span className="muted">{l.source}</span>}
          {l.actions}
          <button className="link" onClick={keep} disabled={kept} title="Keep this in Highlights">{kept ? "Kept" : "Save"}</button>
          {s.ai_enabled && <button className="link" title="Ask the local AI about this" onClick={() => openAsk({ title: l.title, entity: who[0],
            parts: [{ key: "line", kind: "highlight", label: block, text: [said, who.length ? `Countries: ${who.map(name).join(", ")}` : "", l.source ? `Source: ${l.source}` : "", l.url ?? ""].filter(Boolean).join("\n") }] })}>Ask AI</button>}
        </div>
      </div>
      {l.right && <span className="brief-line-right">{l.right}</span>}
    </li>
  );
}
