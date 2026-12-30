"use client";

import { useState } from "react";

type Props = {
  shareText: string;
  shareUrl: string;
};

export function ShareButtons({ shareText, shareUrl }: Props) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(shareText);
      setCopied(true);
      await fetch("/api/events", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ event_name: "share_clicked", payload: { channel: "copy" } }),
      });
      setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  }

  async function onShareClick() {
    await fetch("/api/events", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event_name: "share_clicked", payload: { channel: "x" } }),
    });
  }

  return (
    <div className="flex flex-wrap gap-2">
      <a
        href={shareUrl}
        target="_blank"
        rel="noreferrer"
        onClick={() => void onShareClick()}
        className="rounded bg-ink px-4 py-2 text-sm font-semibold text-white hover:bg-accent"
      >
        Share on X
      </a>
      <button
        type="button"
        onClick={() => void copy()}
        className="rounded border border-rule bg-white px-4 py-2 text-sm font-medium hover:border-ink"
      >
        {copied ? "Copied" : "Copy text"}
      </button>
    </div>
  );
}
