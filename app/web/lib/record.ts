// Record a map or chart as a short video (MP4 where the browser can make one, else WebM), with a title, the
// year shown and the sources drawn on each frame. Frames are copied from the map's or chart's own canvas onto a
// plain canvas that is recorded with MediaRecorder; maps are copied just after each redraw (a WebGL canvas is
// blank between redraws), charts on every animation frame.

import type * as maplibregl from "maplibre-gl";
import { saveUrl } from "@/lib/download";

const maps = new WeakMap<HTMLCanvasElement, maplibregl.Map>();
/** Maps register themselves so a recording can copy each frame right after it is drawn. */
export function registerMap(m: maplibregl.Map) { maps.set(m.getCanvas(), m); }

export type Overlay = { title: string; sub?: () => string; credit?: string };
export type Recording = { stop: () => Promise<void>; cancel: () => void };

export function videoType(): { mime: string; ext: "mp4" | "webm" } | null {
  if (typeof MediaRecorder === "undefined") return null;
  for (const [mime, ext] of [["video/mp4;codecs=avc1", "mp4"], ["video/mp4", "mp4"], ["video/webm;codecs=vp9", "webm"], ["video/webm", "webm"]] as const) {
    if (MediaRecorder.isTypeSupported(mime)) return { mime, ext };
  }
  return null;
}

export function canRecord() { return videoType() !== null && typeof HTMLCanvasElement !== "undefined" && "captureStream" in HTMLCanvasElement.prototype; }

const TOP = 44, FOOT = 22;

/** Start recording the canvas inside `box` (the largest one). Call stop() to save the file. */
export function startRecording(box: HTMLElement, overlay: Overlay, fileBase: string): Recording {
  const kind = videoType();
  if (!kind) throw new Error("This browser cannot record video");
  const canvases = [...box.querySelectorAll("canvas")];
  const src = canvases.sort((a, b) => b.width * b.height - a.width * a.height)[0];
  if (!src) throw new Error("Nothing to record here");
  const scale = Math.min(1, 1920 / src.width);
  const w = Math.round(src.width * scale / 2) * 2, h = Math.round(src.height * scale / 2) * 2;
  const out = document.createElement("canvas");
  out.width = w;
  out.height = h + TOP + FOOT;
  const g = out.getContext("2d")!;
  const css = getComputedStyle(document.documentElement);
  const bg = css.getPropertyValue("--surface").trim() || "#fff";
  const ink = css.getPropertyValue("--ink").trim() || "#111";
  const ink2 = css.getPropertyValue("--ink-2").trim() || "#555";
  const font = css.getPropertyValue("font-family") || "sans-serif";
  const draw = () => {
    g.fillStyle = bg;
    g.fillRect(0, 0, out.width, out.height);
    try { g.drawImage(src, 0, TOP, w, h); } catch { /* a canvas from another site cannot be copied */ }
    g.fillStyle = ink;
    g.font = `600 20px ${font}`;
    g.fillText(overlay.title.slice(0, 90), 12, 28);
    const sub = overlay.sub?.();
    if (sub) {
      g.font = `700 22px ${font}`;
      g.textAlign = "right";
      g.fillText(sub, w - 12, 28);
      g.textAlign = "left";
    }
    if (overlay.credit) {
      g.fillStyle = ink2;
      g.font = `12px ${font}`;
      g.fillText(overlay.credit.slice(0, 160), 12, h + TOP + 15);
    }
  };
  draw();
  const map = maps.get(src);
  let raf = 0;
  if (map) { map.on("render", draw); map.triggerRepaint(); }
  else { const loop = () => { draw(); raf = requestAnimationFrame(loop); }; raf = requestAnimationFrame(loop); }
  // Keep the title (and year) fresh even when the map has nothing new to draw.
  const tick = setInterval(() => { if (map) map.triggerRepaint(); }, 250);
  const stream = out.captureStream(30);
  const rec = new MediaRecorder(stream, { mimeType: kind.mime, videoBitsPerSecond: 6_000_000 });
  const parts: Blob[] = [];
  rec.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
  rec.start(500);
  const end = () => {
    clearInterval(tick);
    if (map) map.off("render", draw); else cancelAnimationFrame(raf);
    stream.getTracks().forEach((t) => t.stop());
  };
  return {
    stop: () => new Promise<void>((done) => {
      rec.onstop = () => {
        end();
        const blob = new Blob(parts, { type: kind.mime.split(";")[0] });
        const url = URL.createObjectURL(blob);
        saveUrl(url, `${fileBase || "recording"}.${kind.ext}`);
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
        done();
      };
      if (rec.state !== "inactive") rec.stop(); else rec.onstop?.(new Event("stop"));
    }),
    cancel: () => { rec.onstop = null; if (rec.state !== "inactive") rec.stop(); end(); },
  };
}
