"use client";

// A one- or two-page brief on a country to print or save as PDF: headline figures, six charts, how it ranks,
// optional AI summary (only when you click), and the sources. /brief?entity=NZL; opened from the country page.

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import ChartCard from "@/components/ChartCard";
import Grid from "@/components/Grid";
import HeadlineTile from "@/components/HeadlineTile";
import { api, askStream, type EntityDetail, type Indicator, type ProfileRow } from "@/lib/api";
import { formatValue, localDay, SOURCE_LABEL } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { useTabName } from "@/lib/tabname";

const CHARTS = ["gdp_growth", "inflation", "unemployment", "govt_debt_gdp", "life_expectancy", "pop_total"];

function Brief() {
  const params = useSearchParams();
  const id = params.get("entity") || "NZL";
  const settings = useSettings();
  const [entity, setEntity] = useState<EntityDetail | null>(null);
  const [profile, setProfile] = useState<ProfileRow[]>([]);
  const [inds, setInds] = useState<Indicator[]>([]);
  const [ai, setAi] = useState<{ text: string; busy: boolean; error?: string; model?: string } | null>(null);
  useEffect(() => {
    api.entity(id).then(setEntity).catch(() => setEntity(null));
    api.profile(id).then(setProfile).catch(() => setProfile([]));
    api.indicators().then(setInds).catch(() => setInds([]));
  }, [id]);
  const byId = useMemo(() => new Map(inds.map((i) => [i.indicator_id, i])), [inds]);
  const charts = CHARTS.map((c) => byId.get(c)).filter((i): i is Indicator => !!i && !!i.available);
  const sources = useMemo(() => [...new Set(profile.map((p) => p.source_id).filter(Boolean))], [profile]);
  const name = entity?.short_name ?? id;
  useTabName(`${name}: brief`);

  const summarise = () => {
    setAi({ text: "", busy: true });
    const facts = profile.map((p) => `${p.name}: ${formatValue(p.value, p.unit, p.decimals)} (${p.period})`).join("\n");
    askStream({
      question: `Write one short paragraph (about 120 words) summarising ${name} for a printed brief, using only these figures. Plain words, no lists.`,
      context: [{ label: `${name}: latest figures`, text: facts }], title: `Brief: ${name}`, page: `/brief?entity=${id}`, entity: id,
    }, (ev) => {
      if (ev.type === "start") setAi((a) => ({ ...(a ?? { text: "", busy: true }), model: ev.model }));
      else if (ev.type === "token") setAi((a) => ({ ...(a ?? { text: "", busy: true }), text: (a?.text ?? "") + ev.text }));
      else if (ev.type === "done") setAi((a) => ({ ...(a ?? { text: "" }), text: ev.answer.answer, busy: false }));
      else if (ev.type === "error") setAi((a) => ({ ...(a ?? { text: "" }), busy: false, error: ev.message }));
    }).catch((e) => setAi({ text: "", busy: false, error: String(e.message || e) }));
  };

  return (
    <Grid className="brief-page">
      <div className="title-row no-print">
        <Link href={`/entity/${id}`}>← Back to {name}</Link>
        <span className="spacer" />
        {settings.ai_enabled && !ai && <button onClick={summarise} title="The local AI writes a paragraph from the figures below; only when you click">Add an AI summary</button>}
        <button onClick={() => window.print()}>Print or save as PDF</button>
      </div>
      <div>
        <h1 style={{ marginBottom: 0 }}>{name}</h1>
        <p className="ink-2" style={{ marginTop: 2 }}>A brief from the world model app, {localDay()}
          {entity?.groups?.length ? ` · member of ${entity.groups.slice(0, 6).map((g) => g.short_name).join(", ")}` : ""}</p>
      </div>
      {ai && (
        <div className="card">
          <h3>In short {ai.model ? <span className="small muted">· written by {ai.model} from the figures below; check it</span> : null}</h3>
          {ai.error ? <p className="error small">{ai.error}</p> : <p>{ai.text || "Writing…"}</p>}
          {!ai.busy && <button className="link small no-print" onClick={() => setAi(null)}>Leave it out</button>}
        </div>
      )}
      <div className="tiles brief-tiles">
        {profile.slice(0, 8).map((p) => <HeadlineTile key={p.indicator_id} p={p} entity={id} />)}
      </div>
      <div className="brief-charts">
        {charts.map((i) => <ChartCard key={i.indicator_id} indicator={i} entities={[{ id, name }]} start={1990} height={200} hideEmpty />)}
      </div>
      <p className="caption">
        Sources: {sources.length ? sources.map((x) => SOURCE_LABEL[x] ?? x).join(", ") : "see each chart"}. Figures as stored on {localDay()}; projections dashed.
        Made with the world model app.
      </p>
    </Grid>
  );
}

export default function BriefPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><Brief /></Suspense>;
}
