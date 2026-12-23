"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, useSyncExternalStore } from "react";
import { menuLabel, viewName } from "@/lib/menu";
import { tabName } from "@/lib/tabname";

// The browser tab's name says what is open first ("Night lights · Satellite · Worldmodel",
// "New Zealand · Worldmodel"), so several open tabs can be told apart.
export default function TabTitle() {
  const path = usePathname();
  const [search, setSearch] = useState("");
  const about = useSyncExternalStore(tabName.subscribe, tabName.get, () => "");
  const parts = [about, viewName(path, search), menuLabel(path, search), "Worldmodel"];
  return (
    <>
      <title suppressHydrationWarning>{parts.filter((x, i) => x && parts.indexOf(x) === i).join(" · ")}</title>
      <Suspense fallback={null}><Address onChange={setSearch} /></Suspense>
    </>
  );
}

// Read apart, so the title itself is in the page before any script runs.
function Address({ onChange }: { onChange: (search: string) => void }) {
  const search = useSearchParams().toString();
  useEffect(() => onChange(search), [search, onChange]);
  return null;
}
