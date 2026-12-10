"use client"; // error boundaries must be client components

import { useEffect } from "react";
import { ProblemReportButton } from "@/components/ProblemReport";

// A page that broke while drawing: say so, offer to try again, and offer the problem report
// (the error text goes in it, with keys and names taken out).
export default function PageError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => { console.error(error); }, [error]);
  const msg = error instanceof Error ? `${error.name}: ${error.message}${error.stack ? `\n${error.stack.split("\n").slice(1, 6).join("\n")}` : ""}` : String(error);
  const where = typeof window !== "undefined" ? window.location.pathname + window.location.search : "";
  return (
    <div className="card" style={{ maxWidth: 760 }}>
      <h2>This page broke while drawing</h2>
      <p className="error small">{error instanceof Error ? error.message : String(error)}</p>
      <p className="small ink-2">The rest of the app still works. Try again, or copy a problem report to send for help.</p>
      <div><button onClick={() => retry()}>Try again</button>{" "}
        <ProblemReportButton what={`Page ${where} broke while drawing:\n${msg}`} className="small" /></div>
    </div>
  );
}
