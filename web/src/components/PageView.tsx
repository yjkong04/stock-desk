"use client";
import { useEffect, useRef } from "react";
import { track } from "@/lib/client";

export function PageView({ path }: { path: string }) {
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    track("page_view", { path });
  }, [path]);
  return null;
}
