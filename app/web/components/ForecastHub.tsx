"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

// One tab bar across the four forecast pages (Predictions, Crowd forecasts, Outlook, Forecasts), so
// they read as one place. Each tab opens the page it lives on; the pages keep their own tabs below.
export const HUB: { href: string; label: string; hint: string }[] = [
  { href: "/predictions?tab=coming", label: "Coming up", hint: "What the app, the crowd and you expect next" },
  { href: "/predictions?tab=back", label: "Look back", hint: "Every call kept with its reasons, what happened, right or wrong" },
  { href: "/predictions?tab=record", label: "Track record", hint: "How each forecast model has done against a plain guess" },
  { href: "/crowd", label: "Crowd", hint: "Polymarket, Metaculus and Manifold questions, pundits and conflict forecasts" },
  { href: "/outlook", label: "Outlook", hint: "Recession odds, nowcasts, the release calendar and Wikipedia attention" },
  { href: "/forecasts", label: "What-if", hint: "Population what-if, statistical forecasts and the synthetic comparison" },
  { href: "/predictions?tab=log", label: "Your calls", hint: "Your log of calls, base rates and the watchlist" },
];

export default function ForecastHub() {
  const path = usePathname();
  const params = useSearchParams();
  const tab = params.get("tab") ?? (path === "/predictions" ? "coming" : "");
  const on = (href: string) => {
    const [base, q] = href.split("?");
    if (base !== path) return false;
    if (!q) return true;
    const want = new URLSearchParams(q).get("tab");
    return want === tab || (want === "log" && ["base", "watchlist"].includes(tab));
  };
  return (
    <nav className="hub-tabs" aria-label="Forecasts">
      <span className="hub-name">Forecasts</span>
      {HUB.map((h) => <Link key={h.href} href={h.href} className={on(h.href) ? "on" : ""} title={h.hint} aria-current={on(h.href) ? "page" : undefined}>{h.label}</Link>)}
    </nav>
  );
}
