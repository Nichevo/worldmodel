import { useEffect, useRef, useState, type RefObject } from "react";

// An element's width on the screen, for pictures drawn at their real size: an SVG stretched to a wide card
// stretches its letters and lines with it.
export function useBoxWidth<T extends HTMLElement>(first: number): [RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(first);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => { if (e.contentRect.width > 0) setW(Math.round(e.contentRect.width)); });
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}
