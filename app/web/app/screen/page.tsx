"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { CardGuard } from "@/components/Grid";
import SinceLastLooked from "@/components/whatsnew/SinceLastLooked";
import { CardView } from "@/components/whatsnew/BoardCards";
import { api, type Indicator } from "@/lib/api";
import { useSettings } from "@/lib/settings";
import { boardsApi, fig, news, type Board, type RecordRow } from "@/lib/whatsnew";

// Screen mode: the whole window, turning through a few panels every so often (Settings > Briefing: Screen mode
// seconds) for a spare screen or a TV. Since you last looked, each board, the latest records and a map of fighting.
// No sound. Esc leaves; the arrow keys step; space pauses.
export default function ScreenPage() {
  const s = useSettings();
  const router = useRouter();
  const [boards, setBoards] = useState<Board[]>([]);
  const [records, setRecords] = useState<RecordRow[]>([]);
  const [inds, setInds] = useState<Map<string, Indicator>>(new Map());
  const [names, setNames] = useState<Map<string, string>>(new Map());
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const [clock, setClock] = useState("");
  useEffect(() => {
    boardsApi.list().then((r) => setBoards(r.boards.filter((b) => b.cards.length))).catch(() => undefined);
    news.records({ limit: 12 }).then((r) => setRecords(r.items)).catch(() => undefined);
    api.indicators().then((xs) => setInds(new Map(xs.map((x) => [x.indicator_id, x])))).catch(() => undefined);
    api.entities().then((xs) => setNames(new Map(xs.map((e) => [e.entity_id, e.name])))).catch(() => undefined);
  }, []);
  const panels = useMemo(() => [
    { key: "since", title: "Since you last looked" },
    ...boards.map((b) => ({ key: `board:${b.id}`, title: b.name })),
    ...(records.length ? [{ key: "records", title: "Records" }] : []),
    { key: "map", title: "Fighting and unrest, last 30 days" },
  ], [boards, records.length]);
  const n = panels.length;
  const secs = Math.max(5, s.screen_seconds ?? 20);
  useEffect(() => {
    if (paused) return;
    const t = setInterval(() => setI((x) => (x + 1) % n), secs * 1000);
    return () => clearInterval(t);
  }, [paused, n, secs]);
  useEffect(() => {
    const tick = () => setClock(new Date().toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }));
    tick();
    const t = setInterval(tick, 30_000);
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") router.push("/briefing");
      else if (e.key === "ArrowRight") setI((x) => (x + 1) % n);
      else if (e.key === "ArrowLeft") setI((x) => (x - 1 + n) % n);
      else if (e.key === " ") { e.preventDefault(); setPaused((p) => !p); }
    };
    window.addEventListener("keydown", key);
    return () => { clearInterval(t); window.removeEventListener("keydown", key); };
  }, [n, router]);
  const p = panels[i % n];
  const board = p.key.startsWith("board:") ? boards.find((b) => `board:${b.id}` === p.key) : null;
  return (
    <div className="screen-mode" role="region" aria-label="Screen mode">
      <div className="screen-head">
        <h1>{p.title}</h1>
        <span className="muted">{clock}</span>
        <span className="spacer" />
        <span className="screen-dots" aria-hidden="true">{panels.map((x, k) => <i key={x.key} className={k === i % n ? "on" : ""} />)}</span>
        <button className="small" onClick={() => setPaused(!paused)}>{paused ? "Play" : "Pause"}</button>
        <Link href="/briefing" className="small">Leave (Esc)</Link>
      </div>
      <div className="screen-panel">
        {p.key === "since" && <CardGuard><SinceLastLooked ready days={1} /></CardGuard>}
        {board && <div className="boards-grid">{board.cards.map((c) => <div key={c.id} className={`board-card size-${c.size}`}><CardGuard><CardView card={c} inds={inds} names={names} /></CardGuard></div>)}</div>}
        {p.key === "records" && <ul className="since-list">{records.map((r) => (
          <li key={`${r.indicator_id}:${r.entity_id}`}><b>{r.kind_name}</b>: {r.indicator_name}, {r.name}: <b>{fig(r.value, r.unit, r.decimals)}</b> <span className="muted">({r.period})</span></li>))}</ul>}
        {p.key === "map" && <iframe title="Map of fighting and unrest" src="/?at=60,20,1.6&show=conflict_events" />}
      </div>
    </div>
  );
}
