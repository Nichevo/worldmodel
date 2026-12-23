"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { CardGuard, Cards } from "@/components/Grid";
import { CardView } from "@/components/whatsnew/BoardCards";
import { api, type Indicator } from "@/lib/api";
import { saveSettings, useSettings } from "@/lib/settings";
import { boardsApi, type Board } from "@/lib/whatsnew";

// Your boards (Mine > Boards): pages of your own, made of live charts, figures, countries and pictures of pages
// pinned from anywhere (a chart's ⋯ menu or More menu). One board can be what the app opens on.
export default function BoardsPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><Boards /></Suspense>;
}

function Boards() {
  const s = useSettings();
  const router = useRouter();
  const params = useSearchParams();
  const [boards, setBoards] = useState<Board[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [inds, setInds] = useState<Map<string, Indicator>>(new Map());
  const [names, setNames] = useState<Map<string, string>>(new Map());
  const load = () => boardsApi.list().then((r) => { setBoards(r.boards); setErr(null); }).catch((e) => setErr(String(e.message || e)));
  useEffect(() => {
    load();
    api.indicators().then((xs) => setInds(new Map(xs.map((i) => [i.indicator_id, i])))).catch(() => undefined);
    api.entities().then((xs) => setNames(new Map(xs.map((e) => [e.entity_id, e.name])))).catch(() => undefined);
  }, []);
  const id = params.get("b") ?? boards?.[0]?.id ?? null;
  const board = boards?.find((b) => b.id === id) ?? null;
  const go = (b: string) => router.replace(`/boards?b=${b}`);
  const act = (fn: () => Promise<unknown>) => fn().then(load).catch((e) => setErr(String(e.message || e)));

  if (err && !boards) return <p className="error">{err}</p>;
  if (!boards) return <p className="muted">Loading…</p>;
  const isStart = s.start_page === "board" && s.start_board === board?.id;
  return (
    <Cards>
      <div className="title-row">
        <h1>Boards</h1>
        {boards.length > 0 && <div className="seg" role="group" aria-label="Board">
          {boards.map((b) => <button key={b.id} className={b.id === board?.id ? "on" : ""} aria-pressed={b.id === board?.id} onClick={() => go(b.id)}>{b.name}</button>)}
        </div>}
        <button className="small" onClick={() => {
          const n = window.prompt("Name of the new board", "My board");
          if (n) boardsApi.add(n).then((b) => { load(); go(b.id); }).catch((e) => setErr(String(e.message || e)));
        }}>New board</button>
        <span className="spacer" />
        {board && <>
          <button className="small" onClick={() => {
            const n = window.prompt("Rename the board", board.name);
            if (n) act(() => boardsApi.change(board.id, { name: n }));
          }}>Rename</button>
          <label className="small" title="Open the app on this board instead of the map or Briefing (Settings > Briefing: What the app opens on)">
            <input type="checkbox" checked={isStart} onChange={(e) => saveSettings(e.target.checked
              ? { start_page: "board", start_board: board.id } : { start_page: "map", start_board: "" })} /> Open the app on this board</label>
          <Link className="small" href="/screen">Screen mode</Link>
          <button className="small link" onClick={() => {
            if (window.confirm(`Delete the board "${board.name}" and its ${board.cards.length} cards?`))
              act(() => boardsApi.remove(board.id)).then(() => router.replace("/boards"));
          }}>Delete board</button>
        </>}
      </div>
      {err && <p className="error small">{err}</p>}
      {!boards.length && <div className="card"><p>No boards yet. Make one with <b>New board</b>, or pin a chart from its menu: <b>⋯ &gt; Pin to a board…</b> on any chart, or <b>More &gt; Pin to a board…</b> on a figure chart.</p></div>}
      {board && <>
        <AddCard board={board} names={names} inds={inds} onAdded={load} />
        {!board.cards.length && <p className="muted">Nothing on this board yet.</p>}
        <div className="boards-grid">
          {board.cards.map((c, i) => (
            <div key={c.id} className={`board-card size-${c.size}`}>
              <div className="board-tools muted">
                <button className="link small" disabled={i === 0} title="Move earlier" onClick={() => {
                  const o = board.cards.map((x) => x.id); [o[i - 1], o[i]] = [o[i], o[i - 1]]; act(() => boardsApi.change(board.id, { order: o }));
                }}>←</button>
                <button className="link small" disabled={i === board.cards.length - 1} title="Move later" onClick={() => {
                  const o = board.cards.map((x) => x.id); [o[i + 1], o[i]] = [o[i], o[i + 1]]; act(() => boardsApi.change(board.id, { order: o }));
                }}>→</button>
                <select className="small" value={c.size} aria-label="Size" onChange={(e) => act(() => boardsApi.changeCard(board.id, c.id, { size: e.target.value }))}>
                  <option value="s">Small</option><option value="m">Medium</option><option value="l">Full width</option></select>
                <span className="spacer" />
                <button className="link small" onClick={() => act(() => boardsApi.removeCard(board.id, c.id))}>Remove</button>
              </div>
              <CardGuard><CardView card={c} inds={inds} names={names} /></CardGuard>
            </div>
          ))}
        </div>
        <p className="caption">Charts and figures are live: they show the latest figures after each refresh. Page cards are pictures taken when you pinned them, with a link back to the page.</p>
      </>}
    </Cards>
  );
}

function AddCard({ board, names, inds, onAdded }: { board: Board; names: Map<string, string>; inds: Map<string, Indicator>; onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<"figure" | "country" | "chart">("figure");
  const [indicator, setIndicator] = useState("");
  const [entity, setEntity] = useState("NZL");
  const [err, setErr] = useState<string | null>(null);
  if (!open) return <p><button className="small" onClick={() => setOpen(true)}>Add a card</button></p>;
  const indList = [...inds.values()].sort((a, b) => a.name.localeCompare(b.name));
  const entList = [...names.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    const ind = inds.get(indicator);
    const title = kind === "country" ? names.get(entity) ?? entity : `${ind?.name ?? indicator}: ${names.get(entity) ?? entity}`;
    boardsApi.addCard(board.id, { kind, indicator: kind === "country" ? undefined : indicator, entity, entities: [entity], title,
      size: kind === "chart" ? "m" : "s" }).then(() => { setOpen(false); onAdded(); }).catch((x) => setErr(String(x.message || x)));
  };
  return (
    <form className="card row wrap" onSubmit={save} style={{ gap: 8 }}>
      <select value={kind} onChange={(e) => setKind(e.target.value as "figure")} aria-label="Kind of card">
        <option value="figure">A figure (latest value)</option><option value="chart">A chart</option><option value="country">A country</option></select>
      {kind !== "country" && <>
        <input list="board-inds" placeholder="Measure…" value={inds.get(indicator)?.name ?? indicator}
          onChange={(e) => { const hit = indList.find((i) => i.name === e.target.value); setIndicator(hit ? hit.indicator_id : e.target.value); }} required />
        <datalist id="board-inds">{indList.map((i) => <option key={i.indicator_id} value={i.name} />)}</datalist>
      </>}
      <select value={entity} onChange={(e) => setEntity(e.target.value)} aria-label="Country">
        {entList.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select>
      <button type="submit">Add</button>
      <button type="button" className="link" onClick={() => setOpen(false)}>Cancel</button>
      {err && <span className="error small">{err}</span>}
    </form>
  );
}
