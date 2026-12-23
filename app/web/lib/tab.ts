import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

// A page's open tab, following ?tab= in the address: a link to another tab of the page you are on, or Back, changes it too.
// An address with no tab, or one the page does not have, opens the first.
export function useTab<T extends string>(tabs: readonly T[], first: T, key = "tab"): [T, (t: T) => void] {
  const asked = useSearchParams().get(key) as T | null;
  const inUrl = asked && tabs.includes(asked) ? asked : first;
  const [tab, setTab] = useState<T>(inUrl);
  useEffect(() => { setTab(inUrl); }, [inUrl]);
  return [tab, setTab];
}
