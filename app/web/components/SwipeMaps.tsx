"use client";

// Two maps of the same place compared: a second map laid over the first and cut at a handle you drag
// (swipe), or two maps side by side, moving together. Used by the Spotting page's water and land change
// tabs and by the main map's "Swipe two layers" (Layers > How solid the pictures are).

import type * as maplibregl from "maplibre-gl";
import { useEffect } from "react";
import { createPortal } from "react-dom";

/** Keeps two maps looking at the same place: whichever moves, the other follows. */
export function useMapSync(a: maplibregl.Map | null, b: maplibregl.Map | null) {
  useEffect(() => {
    if (!a || !b) return;
    let syncing = false;
    const follow = (from: maplibregl.Map, to: maplibregl.Map) => () => {
      if (syncing) return;
      syncing = true;
      try {
        to.jumpTo({ center: from.getCenter(), zoom: from.getZoom(), bearing: from.getBearing(), pitch: from.getPitch() });
      } finally {
        syncing = false;
      }
    };
    const ab = follow(a, b), ba = follow(b, a);
    ab(); // start where the first one is
    a.on("move", ab);
    b.on("move", ba);
    return () => {
      a.off("move", ab);
      b.off("move", ba);
    };
  }, [a, b]);
}

/** The white line and round grip that cut the two maps; drag it, or use the arrow keys. */
export function SwipeHandle({ pos, setPos }: { pos: number; setPos: (p: number) => void }) {
  const drag = (e: React.PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.parentElement?.getBoundingClientRect();
    if (!box) return;
    e.preventDefault();
    e.stopPropagation();
    const move = (ev: PointerEvent) => setPos(Math.max(0, Math.min(100, ((ev.clientX - box.left) / box.width) * 100)));
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  return (
    <div className="swipe-handle" onPointerDown={drag} role="slider" aria-label="Swipe between the two maps" tabIndex={0}
      aria-valuenow={Math.round(pos)} aria-valuemin={0} aria-valuemax={100}
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft") { e.preventDefault(); setPos(Math.max(0, pos - 5)); }
        if (e.key === "ArrowRight") { e.preventDefault(); setPos(Math.min(100, pos + 5)); }
      }}
      style={{ left: `calc(${pos}% - 14px)` }}>
      <div className="swipe-line" />
      <div className="swipe-grip">⇔</div>
    </div>
  );
}

/** A second map drawn over host, showing only right of the handle, with the handle and the two names. */
export function SwipeOver({ host, pos, setPos, left, right, children }: {
  host: maplibregl.Map | null; pos: number; setPos: (p: number) => void; left: string; right: string; children: React.ReactNode;
}) {
  if (!host) return null;
  return createPortal(
    <>
      <div className="swipe-over" style={{ clipPath: `inset(0 0 0 ${pos}%)` }}>{children}</div>
      <SwipeHandle pos={pos} setPos={setPos} />
      <span className="swipe-tag" style={{ left: 8 }} title={left}>{left}</span>
      <span className="swipe-tag" style={{ right: 48 }} title={right}>{right}</span>
    </>,
    host.getContainer(),
  );
}
