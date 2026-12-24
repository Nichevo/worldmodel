"use client";

import { useEffect, useState } from "react";
import { NothingHere } from "@/components/DeadEnd";

// A wrong address. Its last word goes into the search box: /inflation offers the figures on inflation.
export default function NotFound() {
  const [words, setWords] = useState("");
  useEffect(() => {
    const last = window.location.pathname.split("/").filter(Boolean).pop() ?? "";
    try { setWords(decodeURIComponent(last).replace(/[_-]+/g, " ")); } catch { setWords(last); }
  }, []);
  return <NothingHere title="There is no page at this address" words={words} />;
}
