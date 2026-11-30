"use client";

import { useEffect, useRef, useState } from "react";

// One radio station's stream. Nothing plays until Play is pressed; it stops when the card closes,
// another station is picked, or the tab is hidden. Volume starts at half.
export type RadioStation = { id: string; name: string; stream: string; hls?: boolean; homepage?: string | null; codec?: string | null; bitrate?: number | null };

let current: HTMLAudioElement | null = null; // only one station at a time

export default function RadioPlayer({ station }: { station: RadioStation }) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [state, setState] = useState<"stopped" | "loading" | "playing" | "failed">("stopped");
  useEffect(() => {
    const stop = () => {
      const a = audio.current;
      if (!a) return;
      a.pause();
      a.removeAttribute("src");
      a.load();
      if (current === a) current = null;
      setState("stopped");
    };
    const hidden = () => { if (document.visibilityState === "hidden") stop(); };
    document.addEventListener("visibilitychange", hidden);
    return () => { document.removeEventListener("visibilitychange", hidden); stop(); };
  }, [station.id]);
  const play = () => {
    const a = audio.current;
    if (!a) return;
    if (state === "playing" || state === "loading") {
      a.pause();
      a.removeAttribute("src");
      a.load();
      setState("stopped");
      return;
    }
    if (current && current !== a) current.pause();
    current = a;
    a.volume = 0.5;
    a.src = station.stream;
    setState("loading");
    a.play().then(() => setState("playing")).catch(() => setState("failed"));
  };
  return (
    <div className="radio-player">
      {/* preload none: nothing is fetched until Play */}
      <audio ref={audio} preload="none" onError={() => state !== "stopped" && setState("failed")} onPlaying={() => setState("playing")} />
      <button onClick={play} aria-pressed={state === "playing"}>{state === "playing" || state === "loading" ? "■ Stop" : "▶ Play"}</button>
      <span className="small muted">
        {state === "loading" ? " Connecting…" : state === "failed" ? (station.hls ? " This station streams in a format the browser cannot play here." : " The station's stream did not answer.") : ""}
        {[station.codec, station.bitrate ? `${station.bitrate} kbps` : ""].filter(Boolean).join(" · ")}
      </span>
    </div>
  );
}
