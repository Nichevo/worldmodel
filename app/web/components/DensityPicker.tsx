"use client";

import { DENSITIES, setDensity, useDensity } from "@/lib/density";

// The map page's Full, Compact and Focus switch. It lives in the top menu (Nav.tsx) in all three, so it never moves:
// Focus hides the menu around it and leaves the switch where it was.
export default function DensityPicker() {
  const density = useDensity();
  return (
    <div className="seg density" role="group" aria-label="Toolbar size" title="How much room the toolbars take (F steps through them)">
      {DENSITIES.map((d) => (
        <button key={d.id} className={d.id === density ? "on" : ""} aria-pressed={d.id === density} title={d.hint} onClick={() => setDensity(d.id)}>
          {d.label}
        </button>
      ))}
    </div>
  );
}
