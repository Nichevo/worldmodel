"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { catchError, type ErrorInfo } from "next/error";
import { Children, Fragment, isValidElement, useEffect, useRef, type CSSProperties, type HTMLAttributes, type ReactNode } from "react";
import { ProblemReportButton } from "@/components/ProblemReport";

// A card that breaks while drawing says so in its own place, and the rest of the page stays (app/error.tsx
// catches what is left). It tries again by itself when the address changes: another tab, another country.
function Broke({ style }: { style?: CSSProperties }, { error, reset }: ErrorInfo) {
  const at = `${usePathname()}?${useSearchParams()}`.replace(/\?$/, "");
  const first = useRef(at);
  useEffect(() => { if (at !== first.current) reset(); }, [at, reset]);
  useEffect(() => { console.error(error); }, [error]);
  const says = error instanceof Error ? error.message : String(error);
  const msg = error instanceof Error ? `${error.name}: ${error.message}${error.stack ? `\n${error.stack.split("\n").slice(1, 6).join("\n")}` : ""}` : says;
  return (
    <div className="card card-broke" role="alert" style={style}>
      <p><b>This part of the page broke while drawing.</b> <span className="ink-2">The rest still works.</span></p>
      <p className="error small">{says}</p>
      <button className="small" onClick={reset}>Try again</button>{" "}
      <ProblemReportButton what={`Part of ${at} broke while drawing:\n${msg}`} className="small" />
    </div>
  );
}

export const CardGuard = catchError(Broke);

// Each child in a guard of its own (looking inside <>…</> too).
function guarded(children: ReactNode): ReactNode {
  return Children.map(children, (c) => (!isValidElement<{ children?: ReactNode }>(c) ? c
    : c.type === Fragment ? <>{guarded(c.props.children)}</> : <CardGuard>{c}</CardGuard>));
}

// Cards one under the other where there is no grid: a tab's, or (in a box of their own) a page's.
export const Guarded = ({ children }: { children: ReactNode }) => <>{guarded(children)}</>;
export const Cards = ({ children }: { children: ReactNode }) => <div>{guarded(children)}</div>;

// A grid of cards.
export default function Grid({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={className ? `grid ${className}` : "grid"} {...rest}>{guarded(children)}</div>;
}
