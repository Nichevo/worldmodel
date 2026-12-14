"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { onPastCopy } from "@/lib/api";

const when = (iso: string) => {
  const d = new Date(iso);
  return isNaN(+d) ? "before the last refresh"
    : d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
};

// A clear note at the top of the page when any of what it shows is the copy from the build before (the API's kept
// pages, prebuilt.py): just after a refresh, while the new copy is worked out in the background. Cleared on
// moving to another page; Reload fetches again once the new copy is ready.
export default function PastCopyBanner() {
  const [made, setMade] = useState<string | null>(null);
  const path = usePathname();
  useEffect(() => setMade(null), [path]);
  useEffect(() => onPastCopy((_url, at) => setMade((m) => (m && m < at ? m : at))), []);
  if (!made) return null;
  return (
    <div className="banner warn past-copy" role="status">
      <b>Past copy:</b> some of this page is the copy made {when(made)}, from the build before the latest refresh.
      The new copy is being worked out now; figures may change when it is ready.{" "}
      <button className="link" onClick={() => window.location.reload()}>Reload</button>{" · "}
      <Link href="/settings#looking-after">Settings</Link>
    </div>
  );
}
