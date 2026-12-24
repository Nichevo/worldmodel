"use client";

import { useEffect, useState } from "react";
import Fold from "@/components/Fold";
import { api, type ApiKey } from "@/lib/api";
import { JobPanel, KeyInput, useJob } from "@/components/Upkeep";

// Data status > Keys you can add: free (or optional paid) API keys, one line each: what it adds to the app,
// where to sign up, and whether it is set in the .env file. The key itself is never shown.
export default function KeysCard() {
  const [rows, setRows] = useState<ApiKey[] | null>(null);
  const { job, start } = useJob();
  const [tested, setTested] = useState(false);
  const load = () => api.keys().then(setRows).catch(() => setRows([]));
  useEffect(() => { load(); }, []);
  if (!rows || rows.length === 0) return null;
  const isSet = (k: ApiKey) => k.env.every((e) => e.set);
  const missing = rows.filter((k) => !isSet(k));
  const have = rows.filter(isSet);
  const line = (k: ApiKey) => (
    <Fold key={k.source} head={<>
      <span className={`status ${isSet(k) ? "ok" : k.active ? "warn" : "off"}`}>{isSet(k) ? "Set" : k.env.some((e) => e.set) ? "Partly set" : k.active ? "Not set" : k.status[0].toUpperCase() + k.status.slice(1)}</span>
      <span className="grow one-line"><b>{k.name}</b> <span className="small ink-2">{k.unlocks}</span></span>
    </>}>
      {k.unlocks && <p className="small">{k.unlocks}</p>}
      {k.limits && <p className="small ink-2">{k.limits}</p>}
      {(k.signup || k.how) && <p className="small">{k.signup && <a href={k.signup} target="_blank" rel="noreferrer">Sign up</a>}{k.signup && k.how ? ". " : ""}{k.how}</p>}
      <div className="chips-row small">
        <KeyInput envs={k.env.map((e) => e.name)} onSaved={load} />
        {k.env.some((e) => e.set) && k.active && <button className="small" disabled={!!job?.running}
          onClick={() => { setTested(true); start("refresh", [k.source]); }} title="Fetch the source that uses this key now; the result shows at the top of this card">Test it</button>}
      </div>
    </Fold>);
  return (
    <div className="card" id="keys">
      <p className="ink-2" style={{ marginTop: 0 }}>
        {rows.length - missing.length} of {rows.length} set. Press one to sign up and paste its key: it is written to the <code>.env</code> file in the
        worldmodel folder on this computer, never shown again and never sent anywhere else, and works at once. All are free unless the line says otherwise.
      </p>
      {tested && <JobPanel job={job} />}
      {missing.map(line)}
      {have.length > 0 && <Fold start={missing.length === 0} head={<span className="grow ink-2">Already set <span className="small muted">{have.length}</span></span>}>{have.map(line)}</Fold>}
    </div>
  );
}
