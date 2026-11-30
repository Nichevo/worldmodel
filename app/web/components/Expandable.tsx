"use client";

import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

// A picture or video that can be opened much bigger: a small "Bigger" button beside it opens it
// over the whole window; Esc, the × or a click on the dark edge closes it. The content is drawn
// by the caller so it keeps its own state (a camera keeps refreshing while it is big).
export default function Expandable({ title, children, extra }: {
  title?: string;
  children: (big: boolean) => ReactNode;
  extra?: ReactNode; // shown under the big view (a caption or credit)
}) {
  const [big, setBig] = useState(false);
  useEffect(() => {
    if (!big) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setBig(false); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [big]);
  return (
    <div className="expandable">
      {big ? <p className="small muted" style={{ margin: 0 }}>Shown bigger. <button className="link small" onClick={() => setBig(false)}>Back to small</button></p> : children(false)}
      {!big && <button className="expand-btn small" onClick={() => setBig(true)} title="Open it bigger, over the whole window (Esc closes)" aria-label="Show bigger">⤢ Bigger</button>}
      {big && typeof document !== "undefined" && createPortal(
        <div className="media-overlay" role="dialog" aria-modal="true" aria-label={title ?? "Bigger view"} onClick={(e) => { if (e.target === e.currentTarget) setBig(false); }}>
          <div className="media-overlay-box">
            <div className="media-overlay-head">
              <b>{title}</b>
              <button className="close-x" onClick={() => setBig(false)} aria-label="Close" title="Close (Esc)">×</button>
            </div>
            {children(true)}
            {extra && <div className="small muted" style={{ marginTop: 6 }}>{extra}</div>}
          </div>
        </div>, document.body)}
    </div>
  );
}
