import { useSearchParams } from "next/navigation";
import { useEffect, useState, type MouseEvent } from "react";
import { viewIds, type PageViews } from "@/lib/views";

// A page's open tab, following ?tab= in the address: a link to another tab of the page you are on, or Back, changes it too.
// An address with no tab, or one the page does not have, opens the first.
export function useTab<T extends string>(tabs: readonly T[], first: T, key = "tab"): [T, (t: T) => void] {
  const asked = useSearchParams().get(key) as T | null;
  const inUrl = asked && tabs.includes(asked) ? asked : first;
  const [tab, setTab] = useState<T>(inUrl);
  useEffect(() => { setTab(inUrl); }, [inUrl]);
  return [tab, setTab];
}

// The same for a page whose views are listed in lib/views.ts.
export function useView<T extends string>(page: PageViews): [T, (t: T) => void] {
  const ids = viewIds(page) as T[];
  return useTab<T>(ids, ids[0], page.param);
}

// A click on a link to another view of the page you are on: only the address changes, so the view opens at once, with
// nothing asked of the server, and Back returns to the one before. (own: the page does it itself, as its address holds
// more than the view.) Returns whether it did; if not, the link goes there by itself: another page, or a new browser tab.
export function openView(e: MouseEvent, path: string, href: string, own?: () => void): boolean {
  if (e.ctrlKey || e.metaKey || e.shiftKey || href.split("?")[0] !== path) return false;
  e.preventDefault();
  if (own) own();
  else if (href !== window.location.pathname + window.location.search) window.history.pushState(null, "", href);
  return true;
}
