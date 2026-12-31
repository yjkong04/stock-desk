"use client";
import { ALLOCATION_MAX_PCT, ALLOCATION_MIN_PCT, ALLOCATION_STEP_PCT, BENCHMARK_LABEL, DEFAULT_ALLOCATION_PCT } from "@/lib/constants";
import { formatDollars } from "@/lib/game";

type Props = { ticker: string; value: number; equity: number; remainder: number; active: boolean; disabled: boolean; onChange: (pct: number) => void };

export function AllocationSlider({ ticker, value, equity, remainder, active, disabled, onChange }: Props) {
  // An unpicked card previews what would be left if it were picked.
  const left = active ? remainder : remainder - value;
  return (
    <div className="mt-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <label htmlFor={`alloc-${ticker}`} className="font-medium">
          Stake <span className="num ml-1">{value}% · {formatDollars((equity * value) / 100)}</span>
        </label>
        {!disabled && (
          <button type="button" onClick={() => onChange(DEFAULT_ALLOCATION_PCT)} disabled={value === DEFAULT_ALLOCATION_PCT}
            className="rounded border border-rule px-2.5 py-1.5 text-xs hover:border-ink disabled:opacity-40">
            Reset to 20%
          </button>
        )}
      </div>
      <input id={`alloc-${ticker}`} type="range" min={ALLOCATION_MIN_PCT} max={ALLOCATION_MAX_PCT} step={ALLOCATION_STEP_PCT}
        value={value} disabled={disabled} aria-valuetext={`${value}%`} onChange={(e) => onChange(Number(e.target.value))}
        className="mt-2 h-6 w-full accent-accent" />
      {!disabled && (
        <p className={`text-xs ${left < 0 ? "font-semibold text-trail" : "text-mute"}`}>
          {!active && "If picked: "}
          {left < 0 ? `${-left}% over the 100% limit` : `${left}% left in the ${BENCHMARK_LABEL}`}
        </p>
      )}
    </div>
  );
}
