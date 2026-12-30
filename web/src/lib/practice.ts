/** One-session historical practice. Reads bundled history only and never touches live balances. */
import { randomInt } from "node:crypto";
import history from "@/data/history.json";
import { BENCHMARK_LABEL, DEFAULT_ALLOCATION_PCT, PRACTICE_SECONDS, SLATE_SIZE, STARTING_BALANCE } from "./constants";
import { callIsRight, settlePortfolio } from "./game";
import { GameError } from "./service";

export function newRound() {
  const deck = [...history.practice];
  for (let i = deck.length - 1; i > 0; i--) {
    const j = randomInt(i + 1);
    [deck[i], deck[j]] = [deck[j], deck[i]];
  }
  return {
    seconds: PRACTICE_SECONDS,
    separate_from_live: true,
    benchmark: BENCHMARK_LABEL,
    stake: (STARTING_BALANCE * DEFAULT_ALLOCATION_PCT) / 100,
    cards: deck.slice(0, SLATE_SIZE).map((c) => ({
      id: c.id,
      sector: c.sector,
      question: `Did this stock beat the ${BENCHMARK_LABEL} by the next open?`,
      stock: c.stock,
      sp500: c.sp500,
    })),
  };
}
export type PracticeRound = ReturnType<typeof newRound>;

export function settlePractice(body: Record<string, unknown>) {
  const card = history.practice.find((c) => c.id === body.card_id);
  if (!card) throw new GameError("Unknown practice card.");
  const choice = body.choice;
  if (choice !== "beat" && choice !== "trail") throw new GameError("Practice choice must be beat or trail.");
  const settled = settlePortfolio({
    equityBefore: STARTING_BALANCE,
    picks: [{ ticker: card.ticker, choice, allocation_pct: DEFAULT_ALLOCATION_PCT }],
    slateTickers: [card.ticker],
    stockReturns: { [card.ticker]: card.stock_return },
    sp500Return: card.sp500_return,
  });
  return {
    card_id: card.id,
    choice,
    ticker: card.ticker,
    session_date: card.session_date,
    stock_return: card.stock_return,
    sp500_return: card.sp500_return,
    correct: callIsRight(choice, card.stock_return, card.sp500_return),
    dollar_vs_sp500: settled.dollarGapVsSp500,
  };
}
export type PracticeResult = ReturnType<typeof settlePractice>;
