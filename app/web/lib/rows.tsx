import { useEffect, useState, type ReactNode } from "react";

// A long list a page at a time: the first 50 rows, then a button for the next 50 and one for them all. Give back what to
// draw and the buttons to put under it. again: what the list is filtered by; when that changes, it starts from the top.
export function useRows<T>(list: readonly T[], { step = 50, what = "rows", again = "" }: { step?: number; what?: string; again?: string } = {}): { rows: readonly T[]; more: ReactNode } {
  const [n, setN] = useState(step);
  useEffect(() => { setN(step); }, [step, again]);
  const left = list.length - n;
  return {
    rows: left > 0 ? list.slice(0, n) : list,
    more: left > 0 ? (
      <div className="chips-row small more-rows">
        <span className="ink-2">{n.toLocaleString("en")} of {list.length.toLocaleString("en")} {what}</span>
        <button className="small" onClick={() => setN(n + step)}>Show {Math.min(step, left).toLocaleString("en")} more</button>
        {left > step && <button className="small" onClick={() => setN(list.length)}>Show all</button>}
      </div>) : null,
  };
}
