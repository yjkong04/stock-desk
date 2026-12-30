import { BENCHMARK_LABEL, HOOK } from "./constants";
import { formatSignedDollars } from "./game";

export type ShareInput = {
  dayNumber: number;
  dollarGapVsSp500: number;
  beatClaude: number;
  /** Five result squares for settled picks (🟩 beat / 🟥 trail / ⬛ hold|miss), never today's open slate. */
  squares: string[];
};

export function buildShareText(input: ShareInput): string {
  const gap = formatSignedDollars(input.dollarGapVsSp500);
  const squares = input.squares.slice(0, 5).join("");
  return (
    `${HOOK} StockDesk Day ${input.dayNumber} · ${gap} vs ${BENCHMARK_LABEL} · ` +
    `beat Claude ${input.beatClaude}/5. Can you beat me?${squares ? ` ${squares}` : ""}`
  );
}

export function twitterIntentUrl(text: string): string {
  return `https://twitter.com/intent/tweet?text=${encodeURIComponent(text)}`;
}

/** Result square without spoiling tickers: green = beat index, red = trailed, black = hold/miss. */
export function resultSquare(dollarVsSp500: number, choice: string): string {
  if (choice === "hold" || choice === "miss") return "⬛";
  if (dollarVsSp500 > 0) return "🟩";
  if (dollarVsSp500 < 0) return "🟥";
  return "⬛";
}
