"use client";
import type { Choice } from "@/lib/constants";
import type { TodayPayload } from "@/lib/service";
import { AllocationSlider } from "./AllocationSlider";

type Card = NonNullable<TodayPayload["today"]>["cards"][number];
type Props = {
  card: Card; choice: Choice | null; allocation: number; equity: number; remainder: number;
  disabled: boolean; sample: boolean; onChoice: (c: Choice | null) => void; onAllocation: (pct: number) => void;
};

export function SlateCardView({ card, choice, allocation, equity, remainder, disabled, sample, onChoice, onAllocation }: Props) {
  const option = (c: "beat" | "trail", text: string, on: string) => (
    <button type="button" aria-pressed={choice === c} disabled={disabled} onClick={() => onChoice(choice === c ? null : c)}
      className={`min-h-11 flex-1 rounded border text-sm font-semibold sm:max-w-40 ${choice === c ? `${on} border-transparent text-white` : "border-rule bg-white hover:border-ink disabled:opacity-40"}`}>
      {text}
    </button>
  );
  return (
    <article className="panel">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h3 className="font-display text-xl font-semibold">{card.name} <span className="num ml-1 text-sm font-normal text-mute">{card.ticker}</span></h3>
        <span className="shrink-0 text-xs text-mute">{card.sector}</span>
      </div>
      <p className="mt-0.5 text-sm text-mute">{card.selection_reason}</p>
      <p className="mt-4 font-medium">{card.question}</p>
      <div className="mt-2 flex gap-2" role="group" aria-label={`Your call on ${card.ticker}`}>
        {option("beat", "Beat", "bg-beat")}
        {option("trail", "Trail", "bg-trail")}
      </div>
      {disabled && !choice ? (
        <p className="mt-3 text-sm text-mute">No pick. This card tracks the S&amp;P 500.</p>
      ) : (
        <AllocationSlider ticker={card.ticker} value={allocation} equity={equity} remainder={remainder}
          active={Boolean(choice)} disabled={disabled} onChange={onAllocation} />
      )}
      <details className="mt-4 border-t border-rule pt-3 text-sm">
        <summary className="cursor-pointer font-medium text-accent">{sample ? "See the sample Claude call" : "See Claude’s call"}</summary>
        <div className="mt-3 space-y-2 leading-relaxed">
          <p><strong className="capitalize">{card.claude_call}</strong> <span className="text-mute">· {card.confidence} confidence · {sample ? "sample for preview" : "model estimate"}</span></p>
          <p>{card.thesis}</p>
          {card.evidence.length > 0 && (
            <ul className="list-disc space-y-1 pl-5">
              {card.evidence.map((e, i) => (
                <li key={i}><a className="text-accent underline" href={e.url} target="_blank" rel="noreferrer noopener">{e.claim}</a></li>
              ))}
            </ul>
          )}
          <p><strong>What would prove it wrong:</strong> {card.invalidation}</p>
          {card.risks.length > 0 && (
            <div>
              <strong>Risks</strong>
              <ul className="list-disc space-y-1 pl-5">{card.risks.map((r, i) => <li key={i}>{r}</li>)}</ul>
            </div>
          )}
        </div>
      </details>
    </article>
  );
}
