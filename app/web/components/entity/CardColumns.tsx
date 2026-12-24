"use client";

// A part's cards two to a row, each as high up as it fits, so a short card beside a tall one leaves no gap. A card says
// it needs the whole width (wide). One with nothing to show takes no room, and onShown tells which do have something.
import { useEffect, useRef, type ReactNode } from "react";
import { CardGuard } from "@/components/Grid";

const GAP = 16;

export default function CardColumns({ cards, onShown }: { cards: { key: string; el: ReactNode; wide: boolean }[]; onShown?: (keys: string[]) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const keys = cards.map((c) => c.key).join(",");
  const tell = useRef(onShown);
  tell.current = onShown;
  useEffect(() => {
    const all = [...(box.current?.children ?? [])] as HTMLElement[];
    let said = "";
    const fit = () => {
      const shown: string[] = [];
      for (const el of all) {
        const h = Math.ceil(el.getBoundingClientRect().height);
        el.style.gridRowEnd = h ? `span ${h + GAP}` : "";
        if (h) shown.push(el.id.replace("card-", ""));
      }
      if (shown.join() !== said) { said = shown.join(); tell.current?.(shown); }
    };
    const watch = new ResizeObserver(fit);
    all.forEach((el) => watch.observe(el));
    return () => watch.disconnect();
  }, [keys]);
  return (
    <div className="section-cards" ref={box}>
      {cards.map((c) => <div key={c.key} id={`card-${c.key}`} className={c.wide ? "wide" : undefined}><CardGuard>{c.el}</CardGuard></div>)}
    </div>
  );
}
