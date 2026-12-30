import { DISCLAIMER } from "@/lib/constants";

export function Rules() {
  return (
    <details className="panel text-sm leading-relaxed">
      <summary className="cursor-pointer font-semibold">How it works</summary>
      <ul className="mt-3 list-disc space-y-1.5 pl-5">
        <li>Everyone starts with $10,000 in simulated money. Each trading day brings five companies.</li>
        <li>Picks lock at the market open. Results run from that open to the next session&apos;s open.</li>
        <li><strong>Beat</strong> puts your stake in the stock. <strong>Trail</strong> keeps that stake in the S&amp;P 500. There is no shorting.</li>
        <li>Stake 0% to 50% per card in 5% steps, up to 100% in total. The default is 20% ($2,000 on day one). Anything unallocated or unpicked tracks the S&amp;P 500.</li>
        <li>Claude stakes 20% on every card. You beat Claude on a card when your call is right and Claude&apos;s isn&apos;t.</li>
        <li>Your streak counts consecutive days your picks finish ahead of the S&amp;P 500. A missed day tracks the index and resets it.</li>
        <li>Claude&apos;s calls are model estimates and can be wrong. Returns ignore trading costs and dividends.</li>
      </ul>
      <p className="mt-3 text-mute">{DISCLAIMER}</p>
    </details>
  );
}
