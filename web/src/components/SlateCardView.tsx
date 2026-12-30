"use client";

import { useState } from "react";
import { Choice } from "@/lib/constants";
import { AllocationSlider } from "./AllocationSlider";

export type CardViewModel = {
  ticker: string;
  name: string;
  sector: string;
  selection_reason: string;
  question: string;
  claude_call: Choice;
  thesis: string;
  evidence: Array<{ url: string; claim: string }>;
  invalidation: string;
  confidence: string;
};

type Props = {
  card: CardViewModel;
  choice: Choice | null;
  allocation: number;
  equity: number;
  disabled?: boolean;
  onChoice: (choice: Choice) => void;
  onAllocation: (pct: number) => void;
};

export function SlateCardView({
  card,
  choice,
  allocation,
  equity,
  disabled,
  onChoice,
  onAllocation,
}: Props) {
  const [open, setOpen] = useState(false);

  return (
    <article className="animate-rise border border-rule bg-white/70 p-5 shadow-soft backdrop-blur-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h3 className="font-display text-2xl text-ink">
            {card.name}{" "}
            <span className="font-mono text-base text-mute">{card.ticker}</span>
          </h3>
          <p className="mt-1 text-sm text-mute">
            {card.sector} · {card.selection_reason}
          </p>
        </div>
      </div>

      <p className="mt-4 font-medium text-ink">{card.question}</p>

      <div className="mt-3 flex gap-2">
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChoice("beat")}
          className={`min-w-24 rounded px-4 py-2 text-sm font-semibold transition ${
            choice === "beat"
              ? "bg-beat text-white"
              : "border border-rule bg-white text-ink hover:border-beat"
          } disabled:opacity-40`}
        >
          Beat
        </button>
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChoice("trail")}
          className={`min-w-24 rounded px-4 py-2 text-sm font-semibold transition ${
            choice === "trail"
              ? "bg-trail text-white"
              : "border border-rule bg-white text-ink hover:border-trail"
          } disabled:opacity-40`}
        >
          Trail
        </button>
      </div>

      <AllocationSlider
        ticker={card.ticker}
        value={allocation}
        equity={equity}
        onChange={onAllocation}
        disabled={disabled}
      />

      <button
        type="button"
        className="mt-4 text-sm font-medium text-accent underline-offset-2 hover:underline"
        onClick={() => setOpen((v) => !v)}
      >
        {open ? "Hide Claude’s call" : "Show Claude’s call + thesis"}
      </button>

      {open ? (
        <div className="mt-3 border-t border-rule pt-3 text-sm leading-relaxed">
          <p>
            <span className="font-semibold">Claude:</span>{" "}
            <span className="uppercase tracking-wide">{card.claude_call}</span>{" "}
            <span className="text-mute">({card.confidence})</span>
          </p>
          <p className="mt-2">{card.thesis}</p>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {card.evidence.map((e) => (
              <li key={e.url + e.claim}>
                <a
                  className="text-accent underline-offset-2 hover:underline"
                  href={e.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  {e.claim}
                </a>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-mute">
            <span className="font-semibold text-ink">Invalidation:</span> {card.invalidation}
          </p>
        </div>
      ) : null}
    </article>
  );
}
