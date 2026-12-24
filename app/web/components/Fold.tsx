"use client";

import { useState, type ReactNode } from "react";

// One line of a list that opens, when pressed, to show more under it: a day, a problem, a country. What is inside is
// drawn only once it is open, so a list of hundreds stays quick. side: buttons or links at the end of the line, which
// work without opening it. open and onOpen: for a page that keeps track itself; else it remembers on its own.
type Props = { head: ReactNode; side?: ReactNode; children: ReactNode; start?: boolean; open?: boolean; onOpen?: (open: boolean) => void; id?: string; className?: string };

export default function Fold({ head, side, children, start = false, open, onOpen, id, className }: Props) {
  const [own, setOwn] = useState(start);
  const shown = open ?? own;
  return (
    <div className={`fold${shown ? " open" : ""}${className ? ` ${className}` : ""}`} id={id}>
      <div className="fold-line">
        <button className="fold-head" aria-expanded={shown} onClick={() => { setOwn(!shown); onOpen?.(!shown); }}>{head}</button>
        {side}
      </div>
      {shown && <div className="fold-body">{children}</div>}
    </div>
  );
}
