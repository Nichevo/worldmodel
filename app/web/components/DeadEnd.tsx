"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import FindBox from "@/components/FindBox";
import { ProblemReportButton } from "@/components/ProblemReport";
import { useTabName } from "@/lib/tabname";

// Nothing at this address: say so, with the search box already holding what was asked for.
export function NothingHere({ title, words = "", children }: { title: string; words?: string; children?: ReactNode }) {
  useTabName(title);
  return (
    <div className="card dead-end" data-no-page>{/* not noted under Recent (Nav) */}
      <h1>{title}</h1>
      <p className="small ink-2">Search for a page, a country, a city or a figure:</p>
      <FindBox key={words} start={words} autoFocus />
      <p className="small">{children}<Link href="/pages">All pages</Link> · <Link href="/">Map</Link></p>
    </div>
  );
}

// A page about one thing (a country, a figure) that could not be read: no such thing, or something went wrong.
export default function DeadEnd({ what, id, error, list }: { what: string; id: string; error: string; list?: { href: string; label: string } }) {
  const back = list && <><Link href={list.href}>{list.label}</Link> · </>;
  let asked = id;
  try { asked = decodeURIComponent(id); } catch { /* not an encoded address */ }
  const hint = error.split("; ")[1]; // "no map layer x; a refresh loads the map layers"
  if (/^404\b/.test(error)) {
    return <NothingHere title={`No ${what} called ${asked}`} words={asked.replace(/[_-]+/g, " ")}>
      {hint && <>{hint.charAt(0).toUpperCase() + hint.slice(1)}. </>}{back}</NothingHere>;
  }
  return (
    <div className="card dead-end">
      <h1>This page could not be read</h1>
      <p className="error small">{error}</p>
      <p className="small"><button onClick={() => window.location.reload()}>Try again</button>{" "}
        <ProblemReportButton what={`The page of the ${what} ${asked} could not be read: ${error}`} className="small" /></p>
      <p className="small">{back}<Link href="/pages">All pages</Link></p>
    </div>
  );
}
