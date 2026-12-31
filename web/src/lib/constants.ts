/** Shared hosted-game constants. Keep in lockstep with desk/hosted_game.py. */

export const STARTING_BALANCE = 10_000;
export const DEFAULT_ALLOCATION_PCT = 20;
export const ALLOCATION_MIN_PCT = 0;
export const ALLOCATION_MAX_PCT = 50;
export const ALLOCATION_STEP_PCT = 5;
export const SLATE_SIZE = 5;
export const BENCHMARK_LABEL = "S&P 500";
export const DISCLAIMER =
  "Paper-trading experiment with simulated money. Not investment advice.";
export const HOOK = "Your stock picks probably lose to the S&P 500.";
export const PLAYER_COOKIE = "stockdesk_player";
export const PRACTICE_SECONDS = 60;

export type Choice = "beat" | "trail" | "hold";
export type Confidence = "low" | "medium" | "high";
