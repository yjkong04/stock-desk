import { BENCHMARK_LABEL, Choice, HOOK, SLATE_SIZE } from "./constants";
import { callIsRight, formatSignedDollars } from "./game";

export type ShareInput = {
  dayNumber: number;
  dollarGapVsSp500: number;
  beatClaude: number;
  squares: string[];
};

export function buildShareText(input: ShareInput): string {
  const gap = formatSignedDollars(input.dollarGapVsSp500);
  const squares = Array.from({ length: SLATE_SIZE }, (_, i) => input.squares[i] ?? "⬜").join("");
  return (
    `${HOOK} StockDesk Day ${input.dayNumber} · ${gap} vs ${BENCHMARK_LABEL} · ` +
    `beat Claude ${input.beatClaude}/${SLATE_SIZE}. Can you beat me?\n${squares}`
  );
}

export function twitterIntentUrl(text: string): string {
  return `https://twitter.com/intent/tweet?text=${encodeURIComponent(text)}`;
}

/** Green: right call. Red: wrong call. White: no call. Never names a ticker. */
export function resultSquare(choice: Choice, stockReturn: number, sp500Return: number): string {
  if (choice === "hold") return "⬜";
  return callIsRight(choice, stockReturn, sp500Return) ? "🟩" : "🟥";
}
