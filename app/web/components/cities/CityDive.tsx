"use client";

// On any big map: once you zoom in over a city with 50,000 people or more, a button to go down into its
// Inside the city view (3D buildings, suburbs, busy hours), carrying the map's view through so it opens where
// you were looking and tilts down from there.

import type * as maplibregl from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { get } from "@/lib/api";
import { rememberBack } from "@/lib/city3d";

type Near = { city: { city_id: string; name: string; km: number; suburbs: boolean } | null };

export const DIVE_ZOOM = 9.5;

export function insideHref(cityId: string, m?: maplibregl.Map | null): string {
  if (!m) return `/city/${encodeURIComponent(cityId)}/inside`;
  const c = m.getCenter().wrap();
  const v = [c.lng.toFixed(5), c.lat.toFixed(5), m.getZoom().toFixed(2), m.getBearing().toFixed(0), m.getPitch().toFixed(0)].join(",");
  return `/city/${encodeURIComponent(cityId)}/inside?from=${v}`;
}

export default function CityDive({ map }: { map: maplibregl.Map | null }) {
  const [near, setNear] = useState<Near["city"]>(null);
  const asked = useRef("");
  useEffect(() => {
    if (!map) return;
    const check = () => {
      if (map.getZoom() < DIVE_ZOOM) { setNear(null); return; }
      const c = map.getCenter().wrap();
      const key = `${c.lng.toFixed(2)},${c.lat.toFixed(2)}`;
      if (key === asked.current) return;
      asked.current = key;
      get<Near>("/cities/inside/near", { lat: c.lat.toFixed(4), lon: c.lng.toFixed(4) })
        .then((r) => { if (asked.current === key) setNear(r.city); }).catch(() => setNear(null));
    };
    map.on("moveend", check);
    check();
    return () => { map.off("moveend", check); };
  }, [map]);
  if (!near || !map) return null;
  return (
    <a className="city-dive" href={insideHref(near.city_id, map)} onClick={rememberBack} title="Opens the city in 3D where you are looking">
      Inside {near.name} in 3D ›
    </a>
  );
}
