"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "@/lib/ai";
import { api, type ChangedDownload, type QuietLine, type SourceChanges as Changes } from "@/lib/api";

// Data status > Every source: figures that stopped being updated though their download works, and
// downloads whose columns or units changed. Both are found by the app itself (Settings > Looking after the data).
const KIND: Record<QuietLine["kind"], string> = { part: "Part stopped", whole: "All stopped", key: "Your country stopped", straggler: "Single countries" };

type State = { data: Changes | null; quiet: number; changed: number; reload: () => void };

export function useSourceChanges(): State {
  const [data, setData] = useState<Changes | null>(null);
  const reload = useCallback(() => { api.sourceChanges().then(setData).catch(() => setData({ at: null, quiet: [], changed: [] })); }, []);
  useEffect(() => { reload(); }, [reload]);
  return { data, reload, quiet: data?.quiet.filter((q) => !q.ended && q.kind !== "straggler").length ?? 0, changed: data?.changed.length ?? 0 };
}

const copy = (lines: (string | false)[]) =>
  navigator.clipboard?.writeText(lines.filter(Boolean).join("\n")).then(() => toast("Copied: paste it into the project")).catch(() => toast("Could not copy"));

function Quiet({ q, reload }: { q: QuietLine; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const mark = (ended: boolean) => api.quietEnded(q.id, ended).then(reload).catch((e) => toast(String(e.message || e)));
  return (
    <div className={`source-change ${q.ended ? "muted" : ""}`}>
      <div><span className={`pill ${q.ended || q.kind === "straggler" ? "" : "state-failing"}`}>{q.ended ? "Ended" : KIND[q.kind]}</span> <b>{q.name}</b>
        {q.new && <span className="status warn" style={{ marginLeft: 6 }}>new</span>}</div>
      <p className="small">{q.text}</p>
      {q.why && <p className="small ink-2">{q.why}{q.instead.length > 0 && <> See {q.instead.map((i, n) => (
        <span key={i.id}>{n > 0 && ", "}<Link href={`/indicator/${encodeURIComponent(i.id)}`}>{i.name}</Link></span>))}.</>}</p>}
      <div className="chips-row small">
        <button className="small" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide the figures" : "Show the figures"}</button>
        <button className="small" title="Everything needed to look into it, for pasting into the project"
          onClick={() => copy([`Gone quiet: ${q.name} (${q.source_id})`, q.text,
            ...q.members.slice(0, 30).map((m) => `- ${m.indicator_id}: ends ${m.last}${m.stopped ? ` for ${m.stopped}${m.places ? ` of ${m.places}` : ""} (${m.entities.slice(0, 8).map((e) => e.id).join(", ")})` : ""}`),
            q.addresses.length > 0 && `Address used: ${q.addresses.join(" ")}`])}>Copy for Claude</button>
        {q.kind !== "straggler" && !q.why && <button className="small" onClick={() => mark(!q.ended)}
          title={q.ended ? "Raise it again" : "The publisher stopped: do not raise it again"}>{q.ended ? "Not ended after all" : "It really ended"}</button>}
      </div>
      {open && <ul className="small">{q.members.map((m, i) => (
        <li key={i}><Link href={`/indicator/${encodeURIComponent(m.indicator_id)}`}>{m.name}</Link>, ends {m.last}
          {m.entities.length > 0 && <span className="ink-2">: {m.entities.map((e) => e.name).join(", ")}{m.stopped > m.entities.length ? ` and ${m.stopped - m.entities.length} more` : ""}</span>}
          {m.usual_days != null && <span className="ink-2"> (until now never more than {m.usual_days} days old when the next came)</span>}</li>))}</ul>}
    </div>
  );
}

function Changed({ c, busy, refresh, reload }: { c: ChangedDownload; busy: boolean; refresh: (sid: string) => void; reload: () => void }) {
  const all = [...c.why, ...c.gone, ...c.units.map((u) => `unit codes: ${u}`), ...c.rebased.map((r) => `${r} (an index or constant prices, so most likely a new base year)`)];
  return (
    <div className="source-change">
      <div><span className={`pill ${c.held ? "state-failing" : ""}`}>{c.held ? "Held back" : "Layout changed"}</span> <b>{c.name}</b></div>
      <p className="small">{c.held ? `The download of ${c.at.slice(0, 10)} looks wrong, so the app is still using the one before it (${c.against}).`
        : `The download of ${c.at.slice(0, 10)} is in use. It differs from the one before it (${c.against}).`}</p>
      <ul className="small">{all.slice(0, 8).map((t, i) => <li key={i}>{t}</li>)}{all.length > 8 && <li className="muted">and {all.length - 8} more (Copy for Claude has them)</li>}</ul>
      {c.added.length > 0 && <details className="small"><summary>New in it ({c.added.length})</summary><ul>{c.added.map((t) => <li key={t}>{t}</li>)}</ul></details>}
      <div className="chips-row small">
        {c.held && <button className="small" disabled={busy} title="The change is right: use this download and rebuild. The next one is compared with it."
          onClick={() => api.letThrough(c.source_id).then(() => { toast("Let through; refreshing that source and rebuilding"); reload(); refresh(c.source_id); })
            .catch((e) => toast(String(e.message || e)))}>Use it anyway</button>}
        <button className="small" onClick={() => copy([`${c.held ? "Download held back" : "Layout changed"}: ${c.name} (${c.source_id}), ${c.vintage} against ${c.against}`,
          ...all.map((t) => `- ${t}`), ...c.added.map((t) => `- ${t}`), c.addresses.length > 0 && `Address used: ${c.addresses.join(" ")}`])}>Copy for Claude</button>
        {!c.held && <button className="small" onClick={() => api.changeSeen(c.source_id).then(reload).catch((e) => toast(String(e.message || e)))}>Seen</button>}
      </div>
    </div>
  );
}

export default function SourceChanges({ which, changes, busy, refresh, q, inGroup }: {
  which: "quiet" | "changed"; changes: State; busy: boolean; refresh: (sid: string) => void; q: string; inGroup: (sid: string) => boolean;
}) {
  if (!changes.data) return <p className="muted small">Loading…</p>;
  const want = <T extends { source_id: string; name: string }>(r: T) => inGroup(r.source_id) && `${r.name} ${r.source_id}`.toLowerCase().includes(q.toLowerCase());
  if (which === "changed") {
    const list = changes.data.changed.filter(want);
    return (
      <>
        <p className="small ink-2">Each new download is compared with the last one. A held-back one stays out of the app until you let it through; the others are listed for 45 days.</p>
        {list.length === 0 ? <p className="muted small">None here.</p>
          : list.map((c) => <Changed key={c.source_id} c={c} busy={busy} refresh={refresh} reload={changes.reload} />)}
      </>
    );
  }
  const list = changes.data.quiet.filter(want);
  const open = list.filter((x) => !x.ended && x.kind !== "straggler");
  const alone = list.filter((x) => !x.ended && x.kind === "straggler");
  const ended = list.filter((x) => x.ended);
  return (
    <>
      <p className="small ink-2">
        {changes.data.at ? "These downloads still work, but the figures in them stopped. Looked for after every build; To do only raises what goes quiet from now on."
          : "Not looked for yet: the next refresh or update does it."}
      </p>
      {changes.data.at && open.length === 0 && <p className="muted small">Nothing has gone quiet.</p>}
      {open.map((x) => <Quiet key={x.id} q={x} reload={changes.reload} />)}
      {alone.length > 0 && <details><summary className="small">Single countries far behind the others ({alone.length} source{alone.length === 1 ? "" : "s"})</summary>
        {alone.map((x) => <Quiet key={x.id} q={x} reload={changes.reload} />)}</details>}
      {ended.length > 0 && <details><summary className="small">Marked as ended ({ended.length})</summary>
        {ended.map((x) => <Quiet key={x.id} q={x} reload={changes.reload} />)}</details>}
    </>
  );
}
