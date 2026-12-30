import { DISCLAIMER } from "@/lib/constants";

export function SiteFooter() {
  return (
    <footer className="mt-16 border-t border-rule/80 pt-6 pb-10 text-sm text-mute">
      <p className="max-w-3xl">{DISCLAIMER}</p>
      <p className="mt-2">
        Benchmark is the <span className="text-ink">S&P 500</span>. Starting balance $10,000.
        Unallocated remainder tracks the S&P 500.
      </p>
    </footer>
  );
}
