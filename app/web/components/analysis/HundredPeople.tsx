"use client";

// Learn > The world as 100 people: where they live, how old they are, and how many live in towns, have
// power, use the internet, can read, or live on under $3 a day, each as 100 little people.

import { useEffect, useState } from "react";
import CountryChoice from "@/components/CountryChoice";
import Grid from "@/components/Grid";
import { analysis, type Hundred } from "@/lib/analysis";
import { compact } from "@/lib/format";

const COLOURS = ["--series-1", "--series-2", "--series-3", "--series-4", "--series-5", "--series-6", "--series-7", "--series-8"];

function Person({ colour, label }: { colour: string; label: string }) {
  return (
    <svg width="14" height="22" viewBox="0 0 14 22" aria-hidden>
      <title>{label}</title>
      <circle cx="7" cy="4" r="3.4" fill={colour} />
      <path d="M2 21 V12 a5 5 0 0 1 10 0 V21 Z" fill={colour} />
    </svg>
  );
}

export default function HundredPeople() {
  const [entity, setEntity] = useState("world");
  const [got, setGot] = useState<Hundred | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setGot(null);
    setError(null);
    analysis.hundred(entity).then(setGot).catch((e) => setError(String(e.message || e)));
  }, [entity]);
  return (
    <Grid>
      <div className="controls"><CountryChoice label="Show" value={entity} onChange={setEntity} /></div>
      {error && <p className="error">{error}</p>}
      {!got && !error && <p className="muted">Loading…</p>}
      {got && <>
        <p>If {got.name === "World" || got.entity === "world" ? "the world" : got.name} were 100 people
          {got.each ? <>, each one would stand for about <b>{compact(got.each)}</b> real people</> : null}.</p>
        {!got.rows.length && <p className="muted">No figures stored for this one yet.</p>}
        {got.rows.map((r) => (
          <div className="card hundred" key={r.key}>
            <h3>{r.title} {r.year ? <span className="small muted">· {r.year}</span> : null}</h3>
            <div className="hundred-people" role="img" aria-label={r.groups.map((g) => `${g.people} ${g.label}`).join(", ")}>
              {r.groups.flatMap((g, gi) => Array.from({ length: g.people }, (_, i) => (
                <Person key={`${g.label}-${i}`} colour={g.label === "No" ? "var(--line, #8885)" : `var(${COLOURS[gi % COLOURS.length]})`} label={g.label} />
              )))}
            </div>
            <div className="hundred-key small">
              {r.groups.map((g, gi) => (
                <span key={g.label}><i style={{ background: g.label === "No" ? "var(--line, #8885)" : `var(${COLOURS[gi % COLOURS.length]})` }} />
                  <b>{g.people}</b> {g.label === "Yes" ? r.title.charAt(0).toLowerCase() + r.title.slice(1) : g.label === "No" ? "do not" : g.label}</span>
              ))}
            </div>
          </div>
        ))}
        <p className="caption">Shares rounded so each row adds to 100 (largest remainders). From the latest year each figure has; the year is beside each row.</p>
      </>}
    </Grid>
  );
}
