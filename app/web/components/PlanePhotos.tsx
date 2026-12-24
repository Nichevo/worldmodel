"use client";
import { useEffect, useState } from "react";
import { planePhotos, type PlanePhoto } from "@/lib/ships";

// Photos of a clicked plane (planespotters.net, else Wikimedia Commons), each with its photographer and a
// link to the photo's page, as planespotters.net asks. `max` photos; nothing is shown when none is found.
export function PlanePhotos({ id, reg, max = 3, height = 110 }: { id: string; reg?: string | null; max?: number; height?: number }) {
  const [got, setGot] = useState<{ photos: PlanePhoto[]; note?: string | null } | null>(null);
  useEffect(() => {
    let live = true;
    setGot(null);
    planePhotos(id, reg).then((x) => live && setGot(x)).catch(() => live && setGot({ photos: [] }));
    return () => { live = false; };
  }, [id, reg]);
  if (!got) return <p className="small muted" style={{ margin: "2px 0" }}>Looking for photos…</p>;
  if (!got.photos.length) return null;
  return (
    <div className="plane-photos" style={{ display: "flex", gap: 6, overflowX: "auto", margin: "4px 0" }}>
      {got.photos.slice(0, max).map((ph) => (
        <figure key={ph.thumb} style={{ margin: 0, flex: "0 0 auto" }}>
          <a href={ph.page ?? undefined} target="_blank" rel="noreferrer" title="Open the photo's page">
            <img src={ph.thumb} alt={`Photo of the plane${reg ? ` ${reg}` : ""}`} style={{ height, width: "auto", display: "block", borderRadius: 4 }} loading="lazy" />
          </a>
          <figcaption className="small muted" style={{ fontSize: 11.5 }}>
            © {ph.author ?? "unknown"}{ph.licence ? ` (${ph.licence})` : ""} · <a href={ph.page ?? undefined} target="_blank" rel="noreferrer">{ph.source ?? "source"}</a>
          </figcaption>
        </figure>
      ))}
    </div>
  );
}
