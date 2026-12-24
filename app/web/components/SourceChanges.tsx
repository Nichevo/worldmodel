"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import Fold from "@/components/Fold";
import { toast } from "@/lib/ai";
import { api, type ChangedDownload, type QuietLine, type SourceChanges as Changes } from "@/lib/api";
import { dayText } from "@/lib/format";

// Data status > Needs a look: figures that stopped being updated though their download works, and downloads whose
// columns or units changed. Both are found by the app itself (Settings > Looking after the data). One line each.
const KIND: Record<QuietLine["kind"], string> = { part: "Part stopped", whole: "All stopped", key: "Your country stopped", straggler: "Single countries" };

const copy = (lines: (string | false)[]) =>
  navigator.clipboard?.writeText(lines.filter(Boolean).join("\n")).then(() => toast("Copied: paste it into the project")).catch(() => toast("Could not copy"));

function Quiet({ q, reload }: { q: QuietLine; reload: () => void }) {
  const mark = (ended: boolean) => api.quietEnded(q.id, ended).then(reload).catch((e) => toast(String(e.message || e)));
  return (
    <Fold head={<>
      <span className={`status ${q.ended || q.kind === "straggler" ? "off" : "warn"}`}>{q.ended ? "Ended" : KIND[q.kind]}</span>
      <span className="grow one-line"><b>{q.name}</b>{q.new && <span className="small"> (new)</span>} <span className="small ink-2">{q.text}</span></span>
    </>}>
      <p className="small">{q.text}</p>
      {q.why && <p className="small ink-2">{q.why}{q.instead.length > 0 && <> See {q.instead.map((i, n) => (
        <span key={i.id}>{n > 0 && ", "}<Link href={`/indicator/${encodeURIComponent(i.id)}`}>{i.name}</Link></span>))}.</>}</p>}
      <ul className="small">{q.members.map((m, i) => (
        <li key={i}><Link href={`/indicator/${encodeURIComponent(m.indicator_id)}`}>{m.name}</Link>, ends {dayText(m.last)}
          {m.entities.length > 0 && <span className="ink-2">: {m.entities.map((e) => e.name).join(", ")}{m.stopped > m.entities.length ? ` and ${m.stopped - m.entities.length} more` : ""}</span>}
          {m.usual_days != null && <span className="ink-2"> (until now never more than {m.usual_days} days old when the next came)</span>}</li>))}</ul>
      <div className="chips-row small">
        <button className="small" title="Everything needed to look into it, for pasting into the project"
          onClick={() => copy([`Gone quiet: ${q.name} (${q.source_id})`, q.text,
            ...q.members.slice(0, 30).map((m) => `- ${m.indicator_id}: ends ${m.last}${m.stopped ? ` for ${m.stopped}${m.places ? ` of ${m.places}` : ""} (${m.entities.slice(0, 8).map((e) => e.id).join(", ")})` : ""}`),
            q.addresses.length > 0 && `Address used: ${q.addresses.join(" ")}`])}>Copy for Claude</button>
        {q.kind !== "straggler" && !q.why && <button className="small" onClick={() => mark(!q.ended)}
          title={q.ended ? "Raise it again" : "The publisher stopped: do not raise it again"}>{q.ended ? "Not ended after all" : "It really ended"}</button>}
      </div>
    </Fold>
  );
}

function Changed({ c, busy, refresh, reload }: { c: ChangedDownload; busy: boolean; refresh: (sid: string) => void; reload: () => void }) {
  const all = [...c.why, ...c.gone, ...c.units.map((u) => `unit codes: ${u}`), ...c.rebased.map((r) => `${r} (an index or constant prices, so most likely a new base year)`)];
  return (
    <Fold head={<>
      <span className={`status ${c.held ? "critical" : "warn"}`}>{c.held ? "Held back" : "Layout changed"}</span>
      <span className="grow one-line"><b>{c.name}</b> <span className="small ink-2">{all[0]}{all.length > 1 ? `, and ${all.length - 1} more` : ""}</span></span>
      <span className="small muted nowrap">{dayText(c.at, { year: "auto" })}</span>
    </>}>
      <p className="small">{c.held ? `The download of ${dayText(c.at)} looks wrong, so the app is still using the one before it (${c.against}).`
        : `The download of ${dayText(c.at)} is in use. It differs from the one before it (${c.against}).`}</p>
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
    </Fold>
  );
}

export function ChangesCard({ busy, refresh }: { busy: boolean; refresh: (sid: string) => void }) {
  const [data, setData] = useState<Changes | null>(null);
  const reload = useCallback(() => { api.sourceChanges().then(setData).catch(() => setData({ at: null, quiet: [], changed: [] })); }, []);
  useEffect(() => { reload(); }, [reload]);
  if (!data) return <div className="card" id="source-changes"><h3>Figures that stopped, downloads that changed</h3><p className="muted small">Loading…</p></div>;
  const stopped = data.quiet.filter((x) => !x.ended && x.kind !== "straggler");
  const alone = data.quiet.filter((x) => !x.ended && x.kind === "straggler");
  const ended = data.quiet.filter((x) => x.ended);
  const changed = [...data.changed].sort((a, b) => Number(b.held) - Number(a.held));
  const more = (label: string, list: QuietLine[]) => list.length > 0 && (
    <Fold head={<span className="grow ink-2">{label} <span className="small muted">{list.length}</span></span>}>{list.map((x) => <Quiet key={x.id} q={x} reload={reload} />)}</Fold>);
  return (
    <div className="card" id="source-changes">
      <h3>Downloads that changed ({changed.length})</h3>
      <p className="small ink-2" style={{ marginTop: 0 }}>Each new download is compared with the last one. One that looks wrong is held back: it stays out of the app until you let it through.</p>
      {changed.length === 0 ? <p className="muted small">None.</p> : changed.map((c) => <Changed key={c.source_id} c={c} busy={busy} refresh={refresh} reload={reload} />)}
      <h3 style={{ marginTop: 16 }}>Figures that stopped ({stopped.length})</h3>
      <p className="small ink-2" style={{ marginTop: 0 }}>
        {data.at ? "These downloads still work, but the figures in them ended. Looked for after every build; To do only raises what stops from now on."
          : "Not looked for yet: the next refresh or update does it."}
      </p>
      {data.at && stopped.length === 0 && <p className="muted small">None.</p>}
      {stopped.map((x) => <Quiet key={x.id} q={x} reload={reload} />)}
      {more("Single countries far behind the others", alone)}
      {more("Marked as ended", ended)}
    </div>
  );
}
