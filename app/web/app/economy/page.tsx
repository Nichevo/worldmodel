"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import EconomyGrid from "@/components/EconomyGrid";
import Grid, { Guarded } from "@/components/Grid";
import ShockExplorer from "@/components/ShockExplorer";
import SideTabs from "@/components/SideTabs";
import { CentralBanksTab, CyclesTab, TradeTab } from "@/components/EconomyTrackers";
import { changeText } from "@/components/EconomyNowCard";
import { openHistory } from "@/components/HistoryPopup";
import { api, type EconGrid, type EconWorld } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { periodWords } from "@/lib/period";
import { useTab } from "@/lib/tab";
import { KEY_COUNTRIES } from "@/lib/topics";
import { ECONOMY_VIEWS, viewIds, viewLabel } from "@/lib/views";

// The Economy hub. World now is the front page, World grid has every country against the headline figures (press a
// name for its full economy page), Indicators a board for every figure. Markets, Currencies, the release calendar and
// the forecasts stay on their own pages and are linked from here. Old /economy?set=…&cols=… addresses open the World grid.
const RELATED: [string, string][] = [
  ["Markets", "/sectors?tab=markets"], ["Currencies", "/currencies"], ["Release calendar", "/outlook?tab=calendar"],
  ["Recession odds", "/outlook?tab=recession"], ["Nowcasts", "/outlook?tab=nowcasts"], ["Commodity prices", "/sectors?tab=prices"],
  ["Financial crises", "/crises"], ["Episodes", "/episodes"], ["Statistical forecast", "/forecasts?tab=stat"],
];

const DAY = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

function WorldNow() {
  const [d, setD] = useState<EconWorld | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.economyWorld().then(setD).catch((e) => setErr(String(e.message || e))); }, []);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const name = (id: string) => d.names[id] ?? KEY_COUNTRIES.find((k) => k.id === id)?.name ?? id;
  return (
    <Guarded>
      <Grid className="three" style={{ gap: 10 }}>
        {d.tiles.map((t) => {
          const clickable = t.indicator && t.entity;
          const body = (
            <>
              <div className="small muted">{t.label}</div>
              <div style={{ fontSize: 26, fontWeight: 600 }}>{t.text ?? formatValue(t.value ?? null, t.unit === "%" ? "percent" : "", t.unit === "%" ? 1 : 0)}</div>
              <div className="small muted">{t.note}</div>
            </>
          );
          return (
            <div key={t.id} className="card" style={{ cursor: clickable || t.figure ? "pointer" : undefined }}
              onClick={() => clickable ? openHistory({ indicator: t.indicator!, entity: t.entity!, name: "World", label: t.label })
                : undefined}>
              {t.figure ? <Link href={`/economy/indicator/${t.figure}`} style={{ color: "inherit" }}>{body}</Link> : body}
            </div>
          );
        })}
        {!d.tiles.length && <p className="muted">No headline figures stored yet; run <code>.\refresh.bat</code>.</p>}
      </Grid>
      <Grid className="two">
        <div className="card">
          <h3>Latest figures out, key economies</h3>
          {!d.latest.length ? <p className="small muted">No monthly or quarterly figures from the last five months.</p> : (
            <table className="summary-table small">
              <thead><tr><th>Figure</th><th>For</th><th className="num">Out</th><th className="num">Before</th><th className="num">Change</th></tr></thead>
              <tbody>{d.latest.map((r) => (
                <tr key={`${r.entity_id}-${r.figure}`} style={{ cursor: "pointer" }}
                  onClick={() => openHistory({ indicator: r.indicator_id, entity: r.entity_id, name: r.name, label: r.label, unit: r.unit, decimals: r.decimals })}>
                  <td><Link href={`/economy/${r.entity_id}`} onClick={(e) => e.stopPropagation()}>{r.name}</Link> {r.label.toLowerCase()}</td>
                  <td className="muted">{periodWords(r.period)}</td>
                  <td className="num"><b>{formatValue(r.value, r.unit, r.decimals ?? 1)}</b></td>
                  <td className="num muted">{formatValue(r.before, r.unit, r.decimals ?? 1)}</td>
                  <td className="num">{changeText({ change: r.change, change_kind: r.change_kind, unit: r.unit, decimals: r.decimals })}</td>
                </tr>))}</tbody>
            </table>
          )}
          <p className="caption">Click a row for its whole history.</p>
        </div>
        <div>
          <div className="card">
            <h3>Coming up</h3>
            {!d.coming.length ? <p className="small muted">Nothing in the release calendar for the next three weeks.</p> : (
              <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
                {d.coming.map((c, i) => <li key={i}><b>{DAY(c.date)}</b> · {c.title}{c.estimated ? " (date estimated)" : ""}</li>)}
              </ul>
            )}
            <p className="caption"><Link href="/outlook?tab=calendar">Full release calendar</Link></p>
          </div>
          <div className="card">
            <h3>Central bank moves, last six months</h3>
            {!d.rate_moves.length ? <p className="small muted">No policy rate changes stored for the last six months.</p> : (
              <table className="summary-table small"><tbody>{d.rate_moves.map((m) => (
                <tr key={m.entity_id} style={{ cursor: "pointer" }}
                  onClick={() => openHistory({ indicator: "bis_policy_rate_m", entity: m.entity_id, name: name(m.entity_id), label: "Policy rate" })}>
                  <td><Link href={`/economy/${m.entity_id}`} onClick={(e) => e.stopPropagation()}>{name(m.entity_id)}</Link></td>
                  <td className="num">{m.rate.toFixed(2)}%</td>
                  <td className="num" style={{ color: m.change < 0 ? "var(--pos, #174a9c)" : "var(--neg, #a8460a)" }}>{m.change > 0 ? "+" : ""}{m.change.toFixed(2)}</td>
                </tr>))}</tbody></table>
            )}
            <p className="caption">From the BIS monthly policy rates.</p>
          </div>
        </div>
      </Grid>
      <div className="card">
        <h3>Key economies</h3>
        <div className="chips-row">{d.key.map((k) => <Link key={k} className="chip" href={`/economy/${k}`}>{name(k)}</Link>)}</div>
      </div>
    </Guarded>
  );
}

function Indicators() {
  const [d, setD] = useState<EconGrid | null>(null);
  const [q, setQ] = useState("");
  useEffect(() => { api.economyGrid({ countries: "NZL" }).then(setD).catch(() => setD(null)); }, []);
  const groups = useMemo(() => {
    const out = new Map<string, { id: string; label: string }[]>();
    for (const f of d?.figures ?? []) {
      if (q && !f.label.toLowerCase().includes(q.toLowerCase())) continue;
      out.set(f.group, [...(out.get(f.group) ?? []), f]);
    }
    return [...out.entries()];
  }, [d, q]);
  return (
    <div className="card">
      <div className="row"><h3 style={{ margin: 0 }}>A board for every figure</h3><span className="spacer" />
        <input type="search" placeholder="Find a figure" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Find a figure" /></div>
      <p className="small muted">Every country on one figure over time: a heat table, the share of countries above a line, and the biggest moves.</p>
      {!d ? <p className="muted">Loading…</p> : (
        <div style={{ columns: "3 260px" }}>
          {groups.map(([g, fs]) => (
            <div key={g} style={{ breakInside: "avoid", marginBottom: 10 }}>
              <h4 style={{ margin: "4px 0" }}>{g}</h4>
              {fs.map((f) => <div key={f.id} className="small"><Link href={`/economy/indicator/${f.id}`}>{f.label}</Link></div>)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function EconomyHub() {
  const params = useSearchParams();
  // the list of countries was a view of its own once; the World grid has them all with their figures
  const [tab] = useTab(viewIds(ECONOMY_VIEWS), ["set", "cols", "sort"].some((k) => params.get(k)) || params.get("tab") === "countries" ? "grid" : "world");
  const name = `Economy: ${viewLabel(ECONOMY_VIEWS, tab)}`;
  useEffect(() => { if (tab !== "grid") logHistory({ kind: "page", title: name, url: `/economy?tab=${tab}`, detail: "page" }); }, [name, tab]);
  return (
    <Grid>
      <div className="title-row">
        <h1>Economy</h1>
        <AskButton title={name} parts={() => [{ key: "tab", kind: "data", label: "Economy hub", text: `Economy hub, tab: ${tab}` }]} />
      </div>
      <SideTabs page={ECONOMY_VIEWS} tab={tab}>
      {tab === "world" && <WorldNow />}
      {tab === "grid" && <EconomyGrid />}
      {tab === "indicators" && <Indicators />}
      {tab === "banks" && <CentralBanksTab />}
      {tab === "cycles" && <CyclesTab />}
      {tab === "shocks" && <ShockExplorer groups={["economy"]} area={params.get("area") ?? undefined} entity={params.get("country") ?? undefined} />}
      {tab === "trade" && <TradeTab />}
      <p className="small muted" style={{ margin: 0 }}>
        See also: {RELATED.map(([l, h], i) => <span key={h}>{i ? " · " : ""}<Link href={h}>{l}</Link></span>)}
      </p>
      </SideTabs>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><EconomyHub /></Suspense>;
}
