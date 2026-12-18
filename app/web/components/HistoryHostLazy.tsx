"use client";

// The history pop-up's listener, on every page. The pop-up itself (and the chart library it draws
// with) loads only the first time something asks for it, so pages without charts stay light.
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import type { HistoryAsk } from "@/components/HistoryPopup";

const EVENT = "wm-history"; // the same as HISTORY_EVENT in HistoryPopup.tsx (importing it would load the pop-up)
const Popup = lazy(() => import("@/components/HistoryPopup").then((m) => ({ default: m.Popup })));

export default function HistoryHostLazy() {
  const [ask, setAsk] = useState<HistoryAsk | null>(null);
  useEffect(() => {
    const on = (e: Event) => setAsk((e as CustomEvent<HistoryAsk>).detail);
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  const close = useCallback(() => setAsk(null), []);
  return ask ? <Suspense fallback={null}><Popup ask={ask} onClose={close} /></Suspense> : null;
}
