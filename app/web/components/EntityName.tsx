"use client";
// A country's or group's name where the data holds only its code (NZL, eu): the code shows until the list of names has arrived.
import { useEntityNames } from "@/lib/flags";

export default function EntityName({ id }: { id: string | null | undefined }) {
  const name = useEntityNames();
  return <>{id ? name(id) : ""}</>;
}
