// The year (or period) a "latest" figure is for, in amber once it is over two years old: the figure is the newest its
// source has, but it is not about now.
export default function Aged({ period }: { period: string | number | null | undefined }) {
  const year = Number(String(period ?? "").slice(0, 4));
  const age = new Date().getFullYear() - year;
  if (!year || age <= 2) return <>{period}</>;
  return <span className="aged" title={`The newest figure its source has is ${age} years old`}>{period}</span>;
}
