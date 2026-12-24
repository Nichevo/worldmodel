"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "@/lib/ai";
import { api, type InboxState, type TodoItem, type TodoList } from "@/lib/api";
import { saveSettings, useSettings } from "@/lib/settings";
import Fold from "@/components/Fold";
import Grid from "@/components/Grid";
import { InboxCard, JobPanel, KeyInput, useJob } from "@/components/Upkeep";

// Everything that needs you to keep the data coming, in one ranked list: files to choose a
// source for, files to load or save, sources failing, keys and forms. Each can be dealt with
// here, marked done (hidden until it changes), snoozed, or its source switched off.

const KIND_TEXT: Record<TodoItem["kind"], string> = {
  inbox: "Choose a source", load: "Ready to load", download: "Save a file", failing: "Failing", check: "A check failed", warning: "Worth a look",
  held: "Held back", quiet: "Gone quiet",
  key: "Add a key", form: "Fill in a form", wish: "Wanted as a source",
};

export default function TodoPage() {
  const s = useSettings();
  const [list, setList] = useState<TodoList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const { job, start } = useJob();
  const busy = !!job?.running;
  const load = useCallback(() => api.todo().then((d) => { setList(d); setError(null); }).catch((e) => setError(String(e.message || e))), []);
  useEffect(() => { load(); }, [load, s.sources_off]);
  const mark = (key: string, action: "done" | "snooze" | "clear", days?: number) =>
    api.todoMark(key, action, days).then(setList).catch((e) => toast(String(e.message || e)));
  const switchOff = (sid: string) => {
    const off = new Set((s.sources_off || "").split(",").filter(Boolean));
    off.add(sid);
    saveSettings({ sources_off: [...off].join(",") }).then(() => toast("Switched off; it is never fetched now (Data status > Every source turns it back on)"));
  };
  const due = (list?.items ?? []).filter((i) => i.kind === "download").map((i) => i.source_id!).filter(Boolean);
  const kinds = [...new Set((list?.items ?? []).map((i) => i.kind))];  // each kind in one card, in the list's own order
  return (
    <Grid>
      <div>
        <h1>To do</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          What the data needs from you, most useful first; press a line for more about it. Things the app is handling by itself (retrying a site, waiting until a
          source is due) are left out. <Link href="/data">Data status</Link> has every source&apos;s details. Datasets you marked
          &quot;Want this as a source&quot; on <Link href="/find">Find data</Link> are listed last and not counted on the menu.
        </p>
      </div>
      <div className="chips-row">
        <button disabled={busy || due.length === 0} onClick={() => start("get", due)}
          title="Opens each due file's download page in your browser, one tab each, then files and loads each file as it lands in Downloads or the inbox">
          Get all {due.length || ""} due files</button>
        <button disabled={busy} onClick={() => start("inbox")} title="File what is in the inbox and recent downloads, load it and rebuild">File them now</button>
        <button disabled={busy} onClick={() => start("refresh")} title="Fetch every source that is due, then rebuild, as refresh.bat does">Refresh everything</button>
        <span className="muted small">Or from PowerShell: <code>.\get.bat</code>, <code>.\load.bat</code>, <code>.\refresh.bat</code></span>
      </div>
      <JobPanel job={job} onDone={load} />
      {error && <p className="error">{error}</p>}
      {!list ? <p className="muted">Loading…</p> : list.items.length === 0 ? (
        <div className="card"><p style={{ margin: 0 }}>Nothing needs you. Every source is loaded or being handled by itself.</p></div>
      ) : (
        <div className="grid todo-list">
          {kinds.map((k) => {
            const items = list.items.filter((it) => it.kind === k);
            return (
              <div key={k} className="card">
                <h3>{KIND_TEXT[k]} <span className="muted small">{items.length}</span></h3>
                {items.map((it) => <Item key={it.key} it={it} busy={busy} start={start} mark={mark} switchOff={switchOff} reload={load} />)}
              </div>
            );
          })}
        </div>
      )}
      {list && list.hidden.length > 0 && (
        <div>
          <button className="link small" onClick={() => setShowHidden(!showHidden)}>
            {showHidden ? "Hide" : "Show"} {list.hidden.length} marked done or snoozed</button>
          {showHidden && <ul className="small">{list.hidden.map((h) => (
            <li key={h.key}>{h.title}: {h.mark?.snooze_until ? `snoozed until ${h.mark.snooze_until}` : `marked done ${h.mark?.at ?? ""}`}
              {" "}<button className="link small" onClick={() => mark(h.key, "clear")}>Show again</button></li>))}</ul>}
        </div>
      )}
      <InboxCard start={() => start("inbox")} busy={busy} />
    </Grid>
  );
}

function Item({ it, busy, start, mark, switchOff, reload }: {
  it: TodoItem; busy: boolean; start: (k: "get" | "load" | "refresh", s?: string[]) => void;
  mark: (key: string, a: "done" | "snooze" | "clear", d?: number) => void; switchOff: (sid: string) => void; reload: () => void;
}) {
  const times = it.times && it.times > 1 ? ` (${it.times} refreshes in a row)` : "";
  const title = it.title.replace(/^Save the file for /, "");  // its card is headed "Save a file"
  const act = (
    <>
      {it.button === "get" && <button className="small" disabled={busy} onClick={() => start("get", [it.source_id!])}
        title="Opens the page and watches Downloads and the inbox; the file is filed and loaded when it lands">Get it</button>}
      {it.button === "load" && <button className="small" disabled={busy} onClick={() => start("load", [it.source_id!])}>Load it now</button>}
      {it.button === "refresh" && <button className="small" disabled={busy} onClick={() => start("refresh", [it.source_id!])}>Try again now</button>}
      {it.button === "let_through" && <button className="small" disabled={busy}
        title="The change is right: use this download and rebuild. The next one is compared with it."
        onClick={() => api.letThrough(it.source_id!).then(() => { toast("Let through; refreshing that source and rebuilding"); start("refresh", [it.source_id!]); })
          .catch((e) => toast(String(e.message || e)))}>Use it anyway</button>}
      {it.button === "ended" && it.quiet_id && <button className="small" title="The publisher stopped: do not raise it again"
        onClick={() => api.quietEnded(it.quiet_id!, true).then(reload).catch((e) => toast(String(e.message || e)))}>It really ended</button>}
      {it.button === "accept_shrink" && <button className="small" disabled={busy}
        title="The source really publishes less now: keep its smaller download and rebuild. Only this download is let through; if it shrinks again, the check stops the build again."
        onClick={() => api.acceptShrink(it.source_id!).then(() => { toast("Accepted; refreshing that source and rebuilding"); start("refresh", [it.source_id!]); })
          .catch((e) => toast(String(e.message || e)))}>Accept the smaller source</button>}
    </>
  );
  return (
    <Fold start={it.kind === "inbox"} head={<><b>{title}</b><span className="grow small ink-2">{it.why}{times}</span></>}
      side={<>{act}<button className="link small" onClick={() => mark(it.key, "done")} title="Hide it until something about it changes">Done</button></>}>
      <p className="small">{it.why}{times}</p>
      {it.what && <p className="small ink-2">{it.what}</p>}
      {it.todo_text && <p className="small ink-2">{it.todo_text}</p>}
      {it.uses > 0 && <p className="small muted">Feeds {it.uses} indicator{it.uses === 1 ? "" : "s"}: {it.uses_names.join(", ")}{it.uses > it.uses_names.length ? "…" : ""}</p>}
      <div className="chips-row small">
        {it.kind === "inbox" && <Assign it={it} reload={reload} />}
        {it.link && it.kind !== "form" && <a href={it.link} target="_blank" rel="noreferrer">{it.kind === "key" ? "Sign up" : it.kind === "wish" ? "Open the dataset" : "Open the download page"}</a>}
        {it.kind === "wish" && <Link href="/find">Find data</Link>}
        {it.kind === "wish" && it.wish_id && <button className="link small" onClick={() => api.findUnwish(it.wish_id!).then(reload)}
          title="Take it off the wish list">Not wanted now</button>}
        {it.kind === "form" && <Link href="/settings">Open Settings</Link>}
        {(it.kind === "held" || it.quiet_id) && <Link href="/data#source-changes">See what changed</Link>}
        {(it.kind === "check" || it.kind === "warning") && !it.quiet_id && <button className="link small" onClick={() => navigator.clipboard?.writeText(
          [`${KIND_TEXT[it.kind]}: ${it.title}`, it.source_id ? `Source: ${it.source_id}` : "", it.why,
            it.times && it.times > 1 ? `${it.times} refreshes in a row` : ""].filter(Boolean).join("\n")).then(() => toast("Copied"))}>Copy details</button>}
        {it.kind === "key" && <KeyInput envs={it.env ?? []} onSaved={reload} />}
        {it.command && <span>or run <code>{it.command}</code></span>}
        {it.folder && it.kind === "download" && <span className="muted">or save it in the inbox, Downloads or <code>{it.folder}</code></span>}
        <button className="link small" onClick={() => mark(it.key, "snooze", 7)}>Snooze a week</button>
        <button className="link small" onClick={() => mark(it.key, "snooze", 30)}>Snooze a month</button>
        {it.source_id && it.kind !== "inbox" && <button className="link small" onClick={() => switchOff(it.source_id!)}
          title={it.uses ? `Never fetch it again; ${it.uses} indicators stay as last loaded` : "Never fetch it again"}>Switch the source off</button>}
      </div>
    </Fold>
  );
}

function Assign({ it, reload }: { it: TodoItem; reload: () => void }) {
  const [sources, setSources] = useState<InboxState["sources"]>([]);
  const [pick, setPick] = useState(it.candidates?.[0] ?? "");
  useEffect(() => { api.inbox().then((b) => setSources(b.sources)).catch(() => {}); }, []);
  const go = () => api.inboxAssign(it.name!, pick).then(() => { toast("Filed; loading it now"); reload(); }).catch((e) => toast(String(e.message || e)));
  return (
    <>
      <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Source">
        <option value="">Choose a source…</option>
        {sources.map((s) => <option key={s.source_id} value={s.source_id}>{s.name}</option>)}
      </select>
      <button className="small" disabled={!pick} onClick={go}>File it</button>
    </>
  );
}
