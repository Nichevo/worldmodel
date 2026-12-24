import type { ReactNode } from "react";

// A map or chart on the left with a long list on the right that is exactly as tall, scrolling by itself: pressing a line
// changes what is drawn right beside it. On a narrow window the list comes under it. head: what stays put above the list
// (its name, a find box, chips). name: the list's name for a screen reader.
export default function Beside({ name, head, list, children }: { name: string; head?: ReactNode; list: ReactNode; children: ReactNode }) {
  return (
    <div className="beside">
      <div className="beside-main grid">{children}</div>
      <section className="beside-list" aria-label={name}>
        <div className="card">
          {head}
          <div className="beside-scroll">{list}</div>
        </div>
      </section>
    </div>
  );
}
