// The mark beside a number that is our estimate (lib/estimates.ts): "est." in a small box, saying
// how it was made on hover.
export default function EstTag({ how }: { how?: string | null }) {
  return <span className="est-tag" title={how || "Our estimate: the source has no value here"}>est.</span>;
}
