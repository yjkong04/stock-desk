"use client";

import { DEFAULT_ALLOCATION_PCT } from "@/lib/constants";

type Props = {
  ticker: string;
  value: number;
  equity: number;
  onChange: (pct: number) => void;
  disabled?: boolean;
};

export function AllocationSlider({ ticker, value, equity, onChange, disabled }: Props) {
  const dollars = Math.round((equity * value) / 100);
  return (
    <div className="mt-3">
      <div className="flex items-center justify-between gap-3 text-sm">
        <label htmlFor={`alloc-${ticker}`} className="text-mute">
          Allocation
        </label>
        <div className="flex items-center gap-2 font-mono text-ink">
          <span>{value}%</span>
          <span className="text-mute">·</span>
          <span>${dollars.toLocaleString("en-US")}</span>
          <button
            type="button"
            disabled={disabled}
            onClick={() => onChange(DEFAULT_ALLOCATION_PCT)}
            className="ml-2 rounded border border-rule px-2 py-0.5 text-xs text-mute hover:border-ink hover:text-ink disabled:opacity-40"
          >
            Reset 20%
          </button>
        </div>
      </div>
      <input
        id={`alloc-${ticker}`}
        type="range"
        min={0}
        max={50}
        step={5}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(Number(e.target.value))}
        className="mt-2 w-full accent-accent"
      />
    </div>
  );
}
