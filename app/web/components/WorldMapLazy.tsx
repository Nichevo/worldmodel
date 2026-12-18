"use client";

// WorldMap, loaded when a page first shows one. The map library is the biggest piece of the web
// app (about 1 MB); pages and cards that only sometimes show a map (a tab, a card further down)
// no longer download and start it before the rest of the page can draw. Same props as WorldMap.
import { lazy, Suspense, type ComponentProps } from "react";

const Map = lazy(() => import("@/components/WorldMap"));

export default function WorldMapLazy(props: ComponentProps<typeof Map>) {
  return (
    <Suspense fallback={<div className={props.fill ? "map-fill" : undefined}><div className="map-wrap" aria-busy="true" /></div>}>
      <Map {...props} />
    </Suspense>
  );
}
