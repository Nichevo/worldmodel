"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { follow } from "@/lib/follow";
import { onTour, readTour, setTour, type TourState } from "@/lib/tour";

// The guided tour's bar along the bottom of the window: what this stop shows, and Back / Next.
// Each stop opens its page, scrolls to its card or section (waiting a few seconds for cards that
// load late) and outlines it. Leaving the tour's page by the menu keeps the tour; End closes it.
export default function TourBar() {
  const [t, setT] = useState<TourState | null>(null);
  const [missing, setMissing] = useState(false);
  const path = usePathname();
  const router = useRouter();
  useEffect(() => { setT(readTour()); return onTour(() => setT(readTour())); }, []);

  const stop = t ? t.tour.stops[t.step] : null;
  const here = !!stop && decodeURIComponent(path) === stop.path.split("?")[0];
  useEffect(() => {
    setMissing(false);
    if (!stop?.target || !here) {
      if (here && !stop?.target) window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    let el: Element | null = null;
    const end = follow(() => document.querySelector(stop.target!), { smooth: true, missing: () => setMissing(true),
      found: (x) => { el = x; x.classList.add("tour-target"); } });
    return () => { end(); el?.classList.remove("tour-target"); };
  }, [stop?.target, stop?.path, here, t?.step]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!t || !stop) return null;
  const go = (step: number) => {
    const next = t.tour.stops[step];
    setTour({ ...t, step });
    if (next.path !== decodeURIComponent(path)) router.push(next.path);
  };
  const n = t.tour.stops.length;
  return (
    <div className="tour-bar" role="dialog" aria-label={`Tour: ${t.tour.name}`}>
      <div className="tour-head small muted">{t.tour.name}, stop {t.step + 1} of {n}</div>
      <p>{stop.text}</p>
      {!here && <p className="small"><button className="link small" onClick={() => router.push(stop.path)}>Back to this stop&apos;s page</button></p>}
      {here && missing && <p className="small muted">This card is not showing here (switched off, or no figures yet), so there is nothing to point at.</p>}
      <div className="chips-row small" style={{ margin: 0 }}>
        <button disabled={t.step === 0} onClick={() => go(t.step - 1)}>Back</button>
        {t.step < n - 1 ? <button className="primary" onClick={() => go(t.step + 1)}>Next</button>
          : <button className="primary" onClick={() => setTour(null)}>Finish</button>}
        <span className="spacer" />
        <button className="link small" onClick={() => setTour(null)}>End tour</button>
      </div>
    </div>
  );
}
