"use client";

import { useState } from "react";
import { toast } from "@/lib/ai";
import { api } from "@/lib/api";

// "Copy a problem report": a short text about what is going wrong (the app's version, the live
// build, the error shown, the last refresh's failures, the end of the job log, changed settings),
// with keys, passwords, e-mail addresses and the user name taken out by the API, ready to paste
// into a message for help. `what` is the error the button sits beside, if any.
export function ProblemReportButton({ what, label = "Copy a problem report", className = "link small" }:
  { what?: string; label?: string; className?: string }) {
  const [text, setText] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const make = async () => {
    setBusy(true);
    try {
      const r = await api.problemReport(what);
      setText(r.text);
      try {
        await navigator.clipboard.writeText(r.text);
        toast("Problem report copied: paste it into your message");
      } catch {
        toast("Select the report below and copy it (this browser would not let the page copy it)");
      }
    } catch (e) {
      toast(`Could not make the report: ${String((e as Error).message ?? e)}`);
    } finally {
      setBusy(false);
    }
  };
  const saveFile = () => {
    if (!text) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    a.download = `worldmodel-problem-${new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-")}.txt`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  return (
    <>
      <button className={className} disabled={busy} onClick={make}
        title="Copies a short report to paste into a message for help. Keys, passwords, e-mail addresses and your user name are taken out.">
        {busy ? "Making the report..." : label}
      </button>
      {text !== null && (
        <div className="problem-report">
          <div className="card-head">
            <b>Problem report copied</b>
            <span className="nowrap"><button className="small" onClick={saveFile}>Save as a file</button>{" "}
              <button className="link small" onClick={() => setText(null)}>Close</button></span>
          </div>
          <pre className="job-log">{text}</pre>
        </div>
      )}
    </>
  );
}
