"use client";
import { useState } from "react";
import { track } from "@/lib/client";
import { DISCLAIMER } from "@/lib/constants";

export function ShareButtons({ text, url, day }: { text: string; url: string; day: number }) {
  const [status, setStatus] = useState("");

  async function copy() {
    track("share_clicked", { channel: "copy", day });
    try {
      await navigator.clipboard.writeText(text);
      setStatus("Copied");
    } catch {
      setStatus("Couldn't copy. Select the text above instead.");
    }
  }

  return (
    <div className="mt-5 rounded border border-rule bg-paper p-4">
      <p className="eyebrow">Share your result</p>
      <p className="mt-2 whitespace-pre-line text-sm">{text}</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <a href={url} target="_blank" rel="noreferrer" className="btn" onClick={() => track("share_clicked", { channel: "x", day })}>
          Share on X
        </a>
        <button type="button" className="btn-quiet" onClick={copy}>
          Copy to clipboard
        </button>
        <span role="status" className="text-sm text-mute">{status}</span>
      </div>
      <p className="mt-3 text-xs text-mute">{DISCLAIMER}</p>
    </div>
  );
}
