"use client";

import { useEffect, useState } from "react";
import { toast } from "@/lib/ai";
import { pred } from "@/lib/predictions";
import { boardsApi, notesApi, type Board, type BoardCard } from "@/lib/whatsnew";

// The small dialogs of "What is new for you": watch a figure, watch a place, pin to a board, add a note.
// Each is the same pop-up as Make a call.
function Shell({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="find-big-back" onClick={onClose}>
      <div className="find-big card dialog-form" role="dialog" aria-modal="true" aria-label={title} style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
        <div className="row"><h2 style={{ fontSize: "1.1rem", margin: 0 }}>{title}</h2><span className="spacer" />
          <button className="link" onClick={onClose} aria-label="Close">Close</button></div>
        {children}
      </div>
    </div>
  );
}

export const FIGURE_OPS: [string, string][] = [
  ["above", "goes above"], ["below", "goes below"], ["move", "moves by more than (%)"],
  ["record", "sets a record (high or low)"], ["surprise", "comes out outside the app's 80% range"],
];

// Watch a figure: the Briefing's "Since last visit" and Your watchlist say when it happens.
export function WatchFigureDialog({ indicator, name, entities, unit, onClose }: {
  indicator: string; name: string; entities: { id: string; name: string }[]; unit: string; onClose: () => void;
}) {
  const [entity, setEntity] = useState(entities[0]?.id ?? "");
  const [op, setOp] = useState("above");
  const [threshold, setThreshold] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const needs = op === "above" || op === "below" || op === "move";
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await pred.addWatch({ kind: "indicator", indicator, entity, op: op as "above", threshold: needs && threshold !== "" ? +threshold : null, note: note || null });
      toast("Watching it: the Briefing says when it happens");
      onClose();
    } catch (x) { setErr(String((x as Error).message || x)); }
  };
  return (
    <Shell title={`Watch: ${name}`} onClose={onClose}>
      <form onSubmit={save}>
        {entities.length > 1 && <label>Country <select value={entity} onChange={(e) => setEntity(e.target.value)}>
          {entities.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>}
        <label>Tell me when it <select value={op} onChange={(e) => setOp(e.target.value)}>
          {FIGURE_OPS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        {needs && <label>{op === "move" ? "Percent" : `Line (${unit || "value"})`} <input type="number" step="any" value={threshold}
          onChange={(e) => setThreshold(e.target.value)} required={op !== "move"} placeholder={op === "move" ? "5" : ""} /></label>}
        <label>Note (optional) <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} /></label>
        {err && <p className="error small">{err}</p>}
        <button type="submit">Watch</button>
        <p className="caption">Checked after each refresh. A record is the highest or lowest since the figures began; a surprise is a new figure outside the range the app&apos;s own forecast gave.</p>
      </form>
    </Shell>
  );
}

export const PLACE_CHECKS: [string, string][] = [
  ["fighting", "fighting (deaths reported)"], ["quakes", "earthquakes M6+"], ["events", "new events"],
  ["crisis", "CrisisWatch worse"], ["stress", "Stress now jumps"], ["signals", "warning signs (GPS jamming, outages, military planes)"],
];

// Watch a place: a country, or a circle on the map, for the checks ticked.
export function WatchPlaceDialog({ entity, entityName, lat, lon, onClose }: {
  entity?: string; entityName?: string; lat?: number; lon?: number; onClose: () => void;
}) {
  const circle = lat != null && lon != null;
  const [km, setKm] = useState(300);
  const [name, setName] = useState(entityName ?? (circle ? `${lat!.toFixed(2)}, ${lon!.toFixed(2)}` : ""));
  const [checks, setChecks] = useState<string[]>(circle ? ["fighting", "quakes"] : PLACE_CHECKS.map(([k]) => k));
  const [err, setErr] = useState<string | null>(null);
  const shown = circle ? PLACE_CHECKS.filter(([k]) => k === "fighting" || k === "quakes" || entity) : PLACE_CHECKS;
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await pred.addWatch({ kind: "place", entity, name: name || null, checks, note: null, ...(circle ? { lat, lon, km } : {}) });
      toast(`Watching ${name || entityName || "this place"}`);
      onClose();
    } catch (x) { setErr(String((x as Error).message || x)); }
  };
  return (
    <Shell title={`Watch ${entityName ?? "this place"}`} onClose={onClose}>
      <form onSubmit={save}>
        <label>Name <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} /></label>
        {circle && <label>Within <input type="number" min={1} max={3000} value={km} onChange={(e) => setKm(+e.target.value)} style={{ width: 80 }} /> km of the spot</label>}
        <fieldset><legend className="small">Tell me about</legend>
          {shown.map(([k, l]) => (
            <label key={k} className="small"><input type="checkbox" checked={checks.includes(k)}
              onChange={(e) => setChecks(e.target.checked ? [...checks, k] : checks.filter((c) => c !== k))} /> {l}</label>))}
        </fieldset>
        {err && <p className="error small">{err}</p>}
        <button type="submit" disabled={!checks.length}>Watch</button>
      </form>
    </Shell>
  );
}

// Pin to a board: a live chart or figure card, or a picture of a page with a link back to it.
export function PinDialog({ card, picture, onClose }: {
  card: Partial<Omit<BoardCard, "picture">>; picture?: () => Promise<string | null>; onClose: () => void;
}) {
  const [boards, setBoards] = useState<Board[] | null>(null);
  const [board, setBoard] = useState("");
  const [fresh, setFresh] = useState("My board");
  const [size, setSize] = useState(card.kind === "figure" ? "s" : "m");
  const [title, setTitle] = useState(card.title ?? "");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    boardsApi.list().then((r) => { setBoards(r.boards); setBoard(r.boards[0]?.id ?? "new"); }).catch((e) => setErr(String(e.message || e)));
  }, []);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const id = board === "new" ? (await boardsApi.add(fresh)).id : board;
      let pic: string | null = null;
      if (card.kind === "page" && picture) { try { pic = await picture(); } catch { /* pinned without a picture */ } }
      await boardsApi.addCard(id, { ...card, title, size: size as "m", ...(pic ? { picture: pic } : {}) });
      toast("Pinned. Mine > Boards");
      onClose();
    } catch (x) { setErr(String((x as Error).message || x)); }
  };
  return (
    <Shell title="Pin to a board" onClose={onClose}>
      {!boards ? <p className="muted small">Loading…</p> : <form onSubmit={save}>
        <label>Board <select value={board} onChange={(e) => setBoard(e.target.value)}>
          {boards.map((b) => <option key={b.id} value={b.id}>{b.name} ({b.cards.length})</option>)}
          <option value="new">New board…</option></select></label>
        {board === "new" && <label>Name <input value={fresh} onChange={(e) => setFresh(e.target.value)} maxLength={60} required /></label>}
        <label>Title <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={160} /></label>
        {card.kind !== "figure" && <label>Size <select value={size} onChange={(e) => setSize(e.target.value)}>
          <option value="s">Small</option><option value="m">Medium</option><option value="l">Full width</option></select></label>}
        {err && <p className="error small">{err}</p>}
        <button type="submit">Pin</button>
        <p className="caption">{card.kind === "page" ? "A picture of it as it looks now, with a link back to the page." : "It stays live: the board shows the latest figures."}</p>
      </form>}
    </Shell>
  );
}

// A note on a chart: on one point, or on a date for every chart of the country (or of every country).
export function NoteDialog({ indicator, entities, periods, onClose }: {
  indicator: string; entities: { id: string; name: string }[]; periods: string[]; onClose: () => void;
}) {
  const [entity, setEntity] = useState(entities[0]?.id ?? "");
  const [period, setPeriod] = useState(periods[periods.length - 1] ?? "");
  const [where, setWhere] = useState<"point" | "country" | "all">("point");
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      if (where === "point") await notesApi.add({ kind: "point", indicator, entity, period, text });
      else await notesApi.add({ kind: "date", date: period.replace(/-Q([1-4])$/, (_, q) => `-${String(3 * +q - 2).padStart(2, "0")}`),
        entity: where === "country" ? entity : null, text });
      toast("Note kept. Mine > Notes");
      onClose();
    } catch (x) { setErr(String((x as Error).message || x)); }
  };
  return (
    <Shell title="Add a note" onClose={onClose}>
      <form onSubmit={save}>
        {entities.length > 1 && <label>Country <select value={entity} onChange={(e) => setEntity(e.target.value)}>
          {entities.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>}
        <label>At <select value={period} onChange={(e) => setPeriod(e.target.value)}>
          {[...periods].reverse().map((p) => <option key={p} value={p}>{p}</option>)}</select></label>
        <label>Show it on <select value={where} onChange={(e) => setWhere(e.target.value as "point")}>
          <option value="point">this figure only</option>
          <option value="country">every chart of this country, on this date</option>
          <option value="all">every chart, on this date</option></select></label>
        <label>Note <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} required autoFocus /></label>
        {err && <p className="error small">{err}</p>}
        <button type="submit">Keep the note</button>
      </form>
    </Shell>
  );
}

// A note on a spot of the map (shown by the map layer "Your notes").
export function PlaceNoteDialog({ lat, lon, onClose }: { lat: number; lon: number; onClose: () => void }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await notesApi.add({ kind: "place", lat, lon, title: title || null, text });
      toast("Note kept. Switch on the map layer Your notes to see it");
      onClose();
    } catch (x) { setErr(String((x as Error).message || x)); }
  };
  return (
    <Shell title={`Note at ${lat.toFixed(2)}, ${lon.toFixed(2)}`} onClose={onClose}>
      <form onSubmit={save}>
        <label>Title (optional) <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} /></label>
        <label>Note <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} required autoFocus /></label>
        {err && <p className="error small">{err}</p>}
        <button type="submit">Keep the note</button>
      </form>
    </Shell>
  );
}

// Opens the place dialogs asked for from the map's right-click menu (an event, since the map builds its menu by hand).
export function PlaceDialogsHost() {
  const [d, setD] = useState<{ kind: "watch" | "note"; lat: number; lon: number } | null>(null);
  useEffect(() => {
    const on = (e: Event) => setD((e as CustomEvent).detail);
    window.addEventListener("wm:place-dialog", on);
    return () => window.removeEventListener("wm:place-dialog", on);
  }, []);
  if (!d) return null;
  return d.kind === "watch" ? <WatchPlaceDialog lat={d.lat} lon={d.lon} onClose={() => setD(null)} />
    : <PlaceNoteDialog lat={d.lat} lon={d.lon} onClose={() => setD(null)} />;
}
