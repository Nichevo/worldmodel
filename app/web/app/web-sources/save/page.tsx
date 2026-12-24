"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "@/lib/ai";
import { api, type JobBrief, type QueueItem, type SaveQueue, type WebPage } from "@/lib/api";
import Grid from "@/components/Grid";
import { JobPanel, useJob } from "@/components/Upkeep";

// Pages to save: the pages a site keeps from programs, saved from your own browser in any
// order, with no timer per page. Each file is checked as soon as it lands (in Downloads, the
// source's var\manual folder, or dropped here), and its row says how it went.

const STATUS: Record<QueueItem["status"] | "not_opened" | "opened", { label: string; cls: string }> = {
  arrived: { label: "Arrived and checked", cls: "state-ok" },
  turned_down: { label: "Turned down", cls: "state-failing" },
  waiting: { label: "Waiting for you", cls: "state-due" },
  opened: { label: "Opened, waiting for you", cls: "state-due" },
  not_opened: { label: "Not opened yet", cls: "state-off" },
};

const asItem = (p: WebPage): QueueItem => ({
  id: p.id, source: p.source, what: p.what, url: p.url, how: p.how, hint: p.hint ?? "", status: "waiting", note: "", file: null, at: null,
});

export default function SavePagesPage() {
  const [queue, setQueue] = useState<SaveQueue | null>(null);
  const [due, setDue] = useState<WebPage[]>([]);
  const [asked, setAsked] = useState<WebPage[]>([]);
  const [jobBrief, setJobBrief] = useState<JobBrief | null>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const { job, reload } = useJob();

  const load = useCallback(() => api.webQueue().then((d) => { setQueue(d.queue); setDue(d.due); setJobBrief(d.job); }).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const t = setInterval(load, queue?.running ? 3000 : 15000);
    return () => clearInterval(t);
  }, [queue?.running, load]);
  // ?pages=a,b: pages asked for by name (Save again on Web sources), due or not.
  useEffect(() => {
    const want = new URLSearchParams(window.location.search).get("pages");
    if (!want) return;
    const ids = new Set(want.split(","));
    api.webSources().then((d) => setAsked(d.sources.flatMap((s) => s.pages).filter((p) => ids.has(p.id)))).catch(() => {});
  }, []);

  const watching = !!queue?.running;
  // While a watch runs, or after one, its list; otherwise the pages due now (plus any asked for).
  const fromQueue = queue && queue.items.length > 0 && (watching || queue.items.some((i) => i.status !== "waiting"));
  const items: QueueItem[] = fromQueue ? queue!.items
    : [...due, ...asked.filter((a) => !due.some((d) => d.id === a.id))].map(asItem);
  const arrived = items.filter((i) => i.status === "arrived").length;
  const otherJob = jobBrief?.running && jobBrief.kind !== "watch";

  const opened = async (it: QueueItem) => {
    try {
      const r = await api.webOpened(it.id);
      if (r.note !== "Watching") toast(r.note);
      setTimeout(() => { load(); reload(); }, 1500);
    } catch (e) { toast(String((e as Error).message || e)); }
  };
  const drop = async (files: FileList | null) => {
    if (!files?.length) return;
    for (const f of Array.from(files)) {
      try {
        await api.webDrop(f);
        toast(`${f.name} received; checking it`);
      } catch (e) { toast(`${f.name}: ${String((e as Error).message || e)}`); }
    }
    setTimeout(() => { load(); reload(); }, 2500);
  };
  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await fn();
      if (done) toast(done);
      setTimeout(() => { load(); reload(); }, 1500);
    } catch (e) { toast(String((e as Error).message || e)); } finally { setBusy(false); }
  };

  return (
    <Grid>
      <div>
        <p className="small" style={{ margin: 0 }}><Link href="/web-sources">Web sources</Link> /</p>
        <h1 style={{ marginTop: 4 }}>Pages to save</h1>
        <p className="ink-2" style={{ marginTop: 0, maxWidth: 720 }}>
          These sites turn programs away, so you fetch them in your own browser. Open them in any order and take your time: there
          is no timer per page. Each file is checked the moment it lands, and its row shows how it went.
        </p>
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 20, alignItems: "flex-start" }}>
        <div style={{ flex: "999 1 560px", minWidth: 0, display: "grid", gap: 14 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            {items.length > 1 && <button disabled={busy} onClick={() => act(() => api.webOpenAll(items.filter((i) => i.status !== "arrived").map((i) => i.id)))}
              title="Opens each page still waiting in this computer's own browser, a few seconds apart">Open all {items.filter((i) => i.status !== "arrived").length} in my browser</button>}
            {!watching && items.length > 0 && <button disabled={busy || !!otherJob} onClick={() => act(() => api.webRun("watch", items.map((i) => i.id)), "Watching for them")}>Start watching</button>}
            {watching && <span className="small muted">Watching until {queue?.until ? new Date(queue.until).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "later"}.{" "}
              <button className="link small" disabled={busy} onClick={() => act(() => api.webStopWatch(), "Stopped watching; the rest stay on the list")}>Stop watching</button></span>}
            {otherJob && <span className="small muted">{jobBrief?.label} is running; watching starts once it is done.</span>}
          </div>

          <div className="card" style={{ padding: 0 }}>
            {items.length === 0 && <p className="muted" style={{ padding: "12px 16px", margin: 0 }}>Nothing to save: every page was saved recently. <Link href="/web-sources">Back to Web sources</Link>.</p>}
            {items.map((it) => {
              const key = it.status === "waiting" ? (it.opened_at ? "opened" : "not_opened") : it.status;
              const st = STATUS[key];
              return (
                <div key={it.id} style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap", padding: "12px 16px", borderBottom: "1px solid var(--grid)" }}>
                  <div style={{ flex: "1 1 260px", minWidth: 0 }}>
                    <b>{it.what}</b>
                    <div className="small muted">{new URL(it.url).host}: {it.hint}</div>
                  </div>
                  <div style={{ flex: "1 1 240px", minWidth: 0 }} className="small">
                    <span className={`pill ${st.cls}`}>{st.label}</span>
                    {it.note && <div className={it.status === "turned_down" ? "error" : "muted"} style={{ marginTop: 3 }}>{it.note}</div>}
                  </div>
                  <a className="button" href={it.url} target="_blank" rel="noreferrer" onClick={() => opened(it)}>
                    {it.status !== "waiting" || it.opened_at ? "Open again" : "Open"}</a>
                </div>
              );
            })}
          </div>

          <div onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); drop(e.dataTransfer.files); }}
            style={{ border: `2px dashed ${over ? "var(--accent)" : "var(--axis)"}`, borderRadius: 10, padding: 22, textAlign: "center",
              background: over ? "var(--surface-2)" : undefined }}>
            <b>Saved it somewhere else? Drop the file here</b>
            <div className="small muted">
              Or <button className="link small" onClick={() => fileInput.current?.click()}>choose a file</button>. The app works out which page it is from what is in it.
            </div>
            <input ref={fileInput} type="file" multiple hidden accept=".html,.htm,.js,.json,.xlsx,.xls,.csv,.zip,.pdf"
              onChange={(e) => { drop(e.target.files); e.target.value = ""; }} aria-label="Choose a saved page or file" />
          </div>
          {(queue?.notes?.length ?? 0) > 0 && <ul className="small error" style={{ margin: 0 }}>{queue!.notes.slice(-4).map((n, i) => <li key={i}>{n}</li>)}</ul>}

          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <button disabled={busy || !arrived} onClick={() => act(() => api.webLoadArrived(), "Loading what arrived, then rebuilding")}>Load what arrived and rebuild</button>
            <span className="small muted">{arrived} of {items.length} ready. You can load now and do the rest later; the list remembers what is still due.</span>
          </div>
          {job?.kind && ["watch", "load"].includes(job.kind) && <JobPanel job={job} onDone={load} />}
        </div>

        <div style={{ flex: "1 1 280px", minWidth: 0, display: "grid", gap: 12 }}>
          <div className="card">
            <h3 style={{ marginTop: 0 }}>How it goes</h3>
            <ol className="small" style={{ paddingLeft: 18, margin: 0 }}>
              <li>Open: the page opens in your own browser, where the site already knows you.</li>
              <li>Pass any check, wait for the real page, then press Ctrl+S (for a spreadsheet, click its link).</li>
              <li>The row turns green, or says what was wrong. Nothing else to do.</li>
            </ol>
          </div>
          <div className="card small">
            <h3 style={{ marginTop: 0 }}>Where it looks</h3>
            {queue?.watching?.length ? <ul style={{ paddingLeft: 18, margin: 0 }}>{queue.watching.map((w) => <li key={w}><code>{w}</code></li>)}</ul>
              : <p style={{ margin: 0 }}>Your Downloads folder, each source&apos;s <code>var\manual</code> folder, and files dropped here.</p>}
            <p className="muted" style={{ marginBottom: 0 }}>Any save type works (Web page complete or HTML only). <code>.\verify.bat</code> still opens the same pages from a console.</p>
          </div>
          <div className="warn-note small">In Firefox, Settings › Applications › Portable Document Format (PDF) › Save File makes archive PDFs land in Downloads.</div>
        </div>
      </div>
    </Grid>
  );
}
