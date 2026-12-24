"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

// Hands over what follows the page's name in the address ("?tab=ice"), again each time it changes: pages change
// their own as you pick a tab or a country. Its own component because reading it waits for the browser, and what
// uses it (the menu bar, the browser tab's name) should be in the page before any script runs.
export default function Address({ onChange }: { onChange: (search: string) => void }) {
  return <Suspense fallback={null}><Read onChange={onChange} /></Suspense>;
}

function Read({ onChange }: { onChange: (search: string) => void }) {
  const params = useSearchParams();
  useEffect(() => onChange(window.location.search), [params, onChange]);
  return null;
}
