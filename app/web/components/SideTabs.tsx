"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Fragment, useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { Guarded } from "@/components/Grid";
import { openView } from "@/lib/tab";
import { useTabName } from "@/lib/tabname";
import { viewHref, type PageViews, type View } from "@/lib/views";

// A page's views as one grouped list down the left side, in place of rows of tab buttons: every view
// shown at once, one click away, staying in sight as you scroll. "Hide list" folds it away (remembered per
// page in this browser) and "Show list" brings it back. On a narrow window the list sits above the content.
type Props = {
  page: PageViews;
  tab: string;
  onPick?: (id: string) => void; // for a page that keeps more than the view in its address (a country, a port); else each name simply opens its own address
  intro?: ReactNode; // what the open view shows, under its name; left out, the line lib/views.ts has for it
  badges?: Record<string, number>; // a small number beside a view (Satellite: new finds this week)
  sub?: { label: string; href: string }[]; // the open view's own parts, listed under its name
  foot?: ReactNode; // more links beneath the list
  bare?: boolean; // the page shows its own headings, and names the browser tab itself
  children: ReactNode;
};

const KEY = (k: string) => `worldmodel-sidetabs-hidden-${k}`;

export default function SideTabs({ page, tab, onPick, intro, badges, sub, foot, bare, children }: Props) {
  const path = usePathname();
  const [hidden, setHidden] = useState(false);
  useEffect(() => { try { setHidden(localStorage.getItem(KEY(page.key)) === "1"); } catch { /* private window */ } }, [page.key]);
  const fold = (h: boolean) => { setHidden(h); try { localStorage.setItem(KEY(page.key), h ? "1" : "0"); } catch { /* private window */ } };
  const here = page.groups.flatMap((x) => x.views).find((v) => v.id === tab);
  useTabName(bare ? null : here?.label);

  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLElement>(null);
  const picked = useRef(false);
  useEffect(() => {
    // a list longer than the window scrolls to the open view
    const l = list.current, on = l?.querySelector<HTMLElement>(".on");
    if (l && on && on.offsetTop + on.offsetHeight > l.scrollTop + l.clientHeight) l.scrollTop = on.offsetTop - l.clientHeight / 2;
    // picked from far down the page: start at the top of the new view
    if (picked.current && box.current && box.current.getBoundingClientRect().top < 0) box.current.scrollIntoView({ block: "start" });
    picked.current = false;
  }, [tab, hidden]);
  const pick = (e: MouseEvent, v: View) => { if (openView(e, path, viewHref(page, v.id), onPick && (() => onPick(v.id)))) picked.current = v.id !== tab; };
  return (
    <div className="side-tabs" ref={box}>
      {!hidden && (
        <nav className="side-tabs-list" aria-label={`${page.title} views`} ref={list}>
          {page.groups.map((x, i) => (
            <div key={x.label || i} className="side-tabs-group" role="group" aria-label={x.label || page.title}>
              {x.label && <div className="side-tabs-head">{x.label}</div>}
              {x.views.map((v) => (<Fragment key={v.id}>
                <Link href={viewHref(page, v.id)} prefetch={(v.at ?? page.href) === path ? false : null} className={v.id === tab ? "on" : ""} aria-current={v.id === tab ? "page" : undefined} title={v.hint} onClick={(e) => pick(e, v)}>
                  {v.label}{badges?.[v.id] ? <span className="badge" title={`${badges[v.id]} new`}>{badges[v.id]}</span> : null}
                </Link>
                {v.id === tab && !!sub?.length && <div className="side-tabs-sub">{sub.map((l) => <Link key={l.href} href={l.href}>{l.label}</Link>)}</div>}
              </Fragment>))}
            </div>
          ))}
          {foot}
          <button className="link-btn side-tabs-fold small" onClick={() => fold(true)} title="Fold the list away to give the page the whole width">Hide list</button>
        </nav>
      )}
      <div className="side-tabs-main grid">
        {(!bare || hidden) && <div className="side-tabs-top">
          <div>
            {hidden && <button className="small" onClick={() => fold(false)} title={`Show the list of ${page.title} views`}>Show list</button>}
            {here && !bare && <h2>{here.label}</h2>}
          </div>
          {!bare && (intro ?? here?.hint) && <p className="ink-2">{intro ?? here?.hint}</p>}
        </div>}
        <Guarded>{children}</Guarded>
      </div>
    </div>
  );
}
