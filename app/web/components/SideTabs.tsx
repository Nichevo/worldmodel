"use client";

import { useEffect, useState, type ReactNode } from "react";
import { Guarded } from "@/components/Grid";
import type { PageViews } from "@/lib/views";

// A page's views as one grouped list down the left side, in place of rows of tab buttons: every view
// shown at once, one click away. "Hide list" folds it away (remembered per page in this browser) and
// "Show list" brings it back. On a narrow window the list sits above the content instead of beside it.
type Props = {
  page: PageViews;
  tab: string;
  onPick: (id: string) => void;
  badges?: Record<string, number>; // a small number beside a view (Satellite: new finds this week)
  children: ReactNode;
};

const KEY = (k: string) => `worldmodel-sidetabs-hidden-${k}`;

export default function SideTabs({ page, tab, onPick, badges, children }: Props) {
  const [hidden, setHidden] = useState(false);
  useEffect(() => { try { setHidden(localStorage.getItem(KEY(page.key)) === "1"); } catch { /* private window */ } }, [page.key]);
  const fold = (h: boolean) => { setHidden(h); try { localStorage.setItem(KEY(page.key), h ? "1" : "0"); } catch { /* private window */ } };
  const group = page.groups.find((x) => x.views.some((v) => v.id === tab));
  const here = group?.views.find((v) => v.id === tab);
  return (
    <div className={`side-tabs${hidden ? " folded" : ""}`}>
      {!hidden && (
        <nav className="side-tabs-list" aria-label={`${page.title} views`}>
          {page.groups.map((x, i) => (
            <div key={x.label || i} className="side-tabs-group" role="group" aria-label={x.label || page.title}>
              {x.label && <div className="side-tabs-head">{x.label}</div>}
              {x.views.map((v) => (
                <button key={v.id} className={v.id === tab ? "on" : ""} aria-current={v.id === tab ? "page" : undefined} onClick={() => onPick(v.id)}>
                  {v.label}{badges?.[v.id] ? <span className="badge" title={`${badges[v.id]} new`}>{badges[v.id]}</span> : null}
                </button>
              ))}
            </div>
          ))}
          <button className="link-btn side-tabs-fold small" onClick={() => fold(true)} title="Fold the list away to give the page the whole width">Hide list</button>
        </nav>
      )}
      <div className="side-tabs-main grid">
        {hidden && (
          <div className="side-tabs-where small">
            <button onClick={() => fold(false)} title={`Show the list of ${page.title} views`}>Show list</button>
            <span className="muted">{[group?.label, here?.label].filter(Boolean).join(" › ")}</span>
          </div>
        )}
        <Guarded>{children}</Guarded>
      </div>
    </div>
  );
}
