"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { openView } from "@/lib/tab";
import { viewHref, type PageViews } from "@/lib/views";

// A page's views as one row of tabs: every page with six or fewer looks the same. (Pages with more list them down the
// left side: components/SideTabs.tsx.) Each name is a link to the view's own address, so Back works and Ctrl+click
// opens it in a new browser tab; the page reads its open view from the address (lib/tab.ts).
type Props = {
  page?: PageViews; // the views, from lib/views.ts
  tabs?: { id: string; label: string; hint?: string }[]; // or, on a page about one thing (a country, a source), a list of its own, kept in ?tab=
  tab: string;
  onPick?: (id: string) => void; // for a page that keeps more than the view in its address (a country, a filter)
  label?: string;
};

export default function Tabs({ page, tabs, tab, onPick, label }: Props) {
  const path = usePathname();
  const views = page ? page.groups.flatMap((g) => g.views.map((v) => ({ ...v, href: viewHref(page, v.id) }))) : (tabs ?? []).map((v) => ({ ...v, href: `${path}?tab=${v.id}` }));
  return (
    <nav className="tab-row" aria-label={label ?? (page ? `${page.title} views` : "Parts of this page")}>
      {views.map((v) => (
        <Link key={v.id} href={v.href} prefetch={false} className={v.id === tab ? "on" : ""} aria-current={v.id === tab ? "page" : undefined} title={v.hint}
          onClick={(e) => openView(e, path, v.href, onPick && (() => onPick(v.id)))}>{v.label}</Link>
      ))}
    </nav>
  );
}
