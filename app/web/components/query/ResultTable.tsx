"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { fmtNum, type Column, type Result, type Row } from "@/lib/query";

// A query's rows as a table: click a heading to sort, a thin bar behind each number shows where it
// stands in its column, and a small year sits beside any figure that is not the latest year shared
// by its column. With `filters`, each column gets a box that narrows the rows (text, or >5, <10).
export function cellText(c: Column, v: unknown): string {
  if (v === null || v === undefined || v === "") return "–";
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "number") return c.kind === "num" || c.kind === "auto" ? fmtNum(v, c.decimals ?? 1) : String(v);
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

function passes(c: Column, v: unknown, f: string): boolean {
  const t = f.trim();
  if (!t) return true;
  const m = /^(>=|<=|>|<|=)\s*(-?[\d.,]+)\s*(k|m|bn)?$/i.exec(t);
  if (m && typeof v === "number") {
    const n = parseFloat(m[2].replace(/,/g, "")) * ({ k: 1e3, m: 1e6, bn: 1e9 }[(m[3] || "").toLowerCase()] ?? 1);
    return m[1] === ">" ? v > n : m[1] === ">=" ? v >= n : m[1] === "<" ? v < n : m[1] === "<=" ? v <= n : v === n;
  }
  return cellText(c, v).toLowerCase().includes(t.toLowerCase());
}

export default function ResultTable({ result, max = 500, filters = false }: { result: Result; max?: number; filters?: boolean }) {
  const [sort, setSort] = useState<{ key: string; desc: boolean } | null>(null);
  const [filter, setFilter] = useState<Record<string, string>>({});
  const cols = result.columns;
  const spans = useMemo(() => {
    const out: Record<string, { lo: number; hi: number; year: number | null }> = {};
    for (const c of cols) {
      if (c.kind !== "num") continue;
      const vals = result.rows.map((r) => r[c.key]).filter((v): v is number => typeof v === "number" && Number.isFinite(v));
      const years = result.rows.map((r) => r["#y:" + c.key]).filter((y): y is number => typeof y === "number");
      out[c.key] = { lo: Math.min(0, ...vals), hi: Math.max(0, ...vals), year: years.length ? Math.max(...years) : null };
    }
    return out;
  }, [result, cols]);
  const rows = useMemo(() => {
    let rs: Row[] = result.rows;
    if (filters) rs = rs.filter((r) => cols.every((c) => passes(c, r[c.key], filter[c.key] || "")));
    if (sort) {
      const k = sort.key;
      rs = [...rs].sort((a, b) => {
        const x = a[k], y = b[k];
        if (x == null || x === "") return 1;
        if (y == null || y === "") return -1;
        const d = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
        return sort.desc ? -d : d;
      });
    }
    return rs;
  }, [result, cols, filters, filter, sort]);
  const unitOf = (c: Column) => (c.unit ? ` (${c.unit})` : "");
  return (
    <div className="query-table-wrap">
      <table className="table query-table">
        <thead>
          <tr>
            <th className="num">#</th>
            {cols.map((c) => (
              <th key={c.key} className={c.kind === "num" ? "num" : ""}>
                <button className="link" title="Sort by this column"
                  onClick={() => setSort(sort?.key === c.key ? { key: c.key, desc: !sort.desc } : { key: c.key, desc: c.kind === "num" })}>
                  {c.label}{unitOf(c)}{sort?.key === c.key ? (sort.desc ? " ▼" : " ▲") : ""}
                </button>
              </th>
            ))}
          </tr>
          {filters && (
            <tr>
              <th />
              {cols.map((c) => (
                <th key={c.key}>
                  <input className="query-filter" value={filter[c.key] || ""} placeholder={c.kind === "num" ? "> 5" : "filter"}
                    onChange={(e) => setFilter({ ...filter, [c.key]: e.target.value })} />
                </th>
              ))}
            </tr>
          )}
        </thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => (
            <tr key={r._id + ":" + i}>
              <td className="num ink-3">{i + 1}</td>
              {cols.map((c) => {
                const v = r[c.key];
                if (c.kind === "num") {
                  const s = spans[c.key];
                  const n = typeof v === "number" ? v : null;
                  const w = n !== null && s && s.hi > s.lo ? Math.abs(n) / Math.max(Math.abs(s.hi), Math.abs(s.lo)) * 100 : 0;
                  const y = r["#y:" + c.key];
                  return (
                    <td key={c.key} className="num query-bar-cell">
                      {w > 0 && <span className={`query-bar${n !== null && n < 0 ? " neg" : ""}`} style={{ width: `${w}%` }} />}
                      <span className="query-num">{cellText(c, v)}</span>
                      {typeof y === "number" && s && y !== s.year && <sub className="ink-3" title="Year of this figure"> {y}</sub>}
                    </td>
                  );
                }
                if (c.kind === "name") {
                  const href = r._entity && r._id === r._entity ? `/entity/${r._entity}` : r._url || null;
                  return <td key={c.key}>{href ? (href.startsWith("http") ? <a href={href} target="_blank" rel="noreferrer">{cellText(c, v)}</a>
                    : <Link href={href}>{cellText(c, v)}</Link>) : cellText(c, v)}</td>;
                }
                return <td key={c.key}>{cellText(c, v)}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > max && <p className="ink-3 small">Showing the first {max.toLocaleString()} of {rows.length.toLocaleString()} rows here.</p>}
      {filters && rows.length < result.rows.length && <p className="ink-3 small">{rows.length.toLocaleString()} of {result.rows.length.toLocaleString()} rows match the filters.</p>}
    </div>
  );
}
