"use client";

import { usePathname } from "next/navigation";
import { useState, useSyncExternalStore } from "react";
import Address from "@/components/Address";
import { pageName, viewName } from "@/lib/menu";
import { tabName } from "@/lib/tabname";

// The browser tab's name says what is open first ("Night lights · Satellite · Worldmodel",
// "New Zealand · Worldmodel"), so several open tabs can be told apart.
export default function TabTitle() {
  const path = usePathname();
  const [search, setSearch] = useState("");
  const about = useSyncExternalStore(tabName.subscribe, tabName.get, () => "");
  const parts = [about || viewName(path, search), pageName(path), "Worldmodel"];
  return (
    <>
      <title suppressHydrationWarning>{parts.filter((x, i) => x && parts.indexOf(x) === i).join(" · ")}</title>
      <Address onChange={setSearch} />
    </>
  );
}
