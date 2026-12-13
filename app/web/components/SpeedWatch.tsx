"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";
import { startVisit } from "@/lib/speed";

/** Starts timing each page as it opens (lib/speed.ts); tabs are noticed by the page's own calls. */
export default function SpeedWatch() {
  const path = usePathname();
  useEffect(() => { startVisit(); }, [path]);
  return null;
}
