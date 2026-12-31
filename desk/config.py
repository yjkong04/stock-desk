"""Project-wide settings. Values mirror the spec; change them here only."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.environ.get("DESK_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "desk.db"
RAW_DIR = DATA_DIR / "raw"
LOG_DIR = DATA_DIR / "logs"
LOCK_PATH = DATA_DIR / "nightly.lock"
EXPENSE_RATIOS_PATH = DATA_DIR / "expense_ratios.csv"
FIDELITY_DIR = Path(os.environ.get("DESK_FIDELITY_DIR", Path.home() / "Documents" / "Finance" / "fidelity"))

MARKET_TZ = "America/New_York"
BENCHMARK = "SPY"
STARTING_CAPITAL_DEFAULT = 25_000.0
MAX_POSITION_PCT = 0.20
SLIPPAGE = 0.0005
MAX_WATCHLIST = 25
PROPOSAL_EXPIRY_TRADING_DAYS = 2
SUMMARY_HISTORY = 3
HORIZONS = {"1w": 5, "1m": 21, "3m": 63}
PRICE_HISTORY_DAYS = 200
NEWS_LIMIT = 15
UNIVERSE_EDGAR_CALLS_PER_SECOND = 2.0
UNIVERSE_YFINANCE_CALLS_PER_SECOND = 1.0
FRED_SERIES = {
    "DGS10": "10-year Treasury yield",
    "CPIAUCSL": "Consumer prices (CPI)",
    "UNRATE": "Unemployment rate",
    "FEDFUNDS": "Fed funds rate",
}

CLAUDE_BIN = os.environ.get("DESK_CLAUDE_BIN", "claude")
CLAUDE_TICKER_MODEL = "sonnet"  # one call per watchlist ticker, every night
CLAUDE_DIGEST_MODEL = "opus"    # one call per night for the Morning Brief digest
CLAUDE_TIMEOUT_S = 600
STALE_LOCK_HOURS = 6

# `cli` keeps local nightly on `claude -p`. `api` uses the Anthropic Messages API.
# `xai` uses the xAI / Grok chat-completions API (hosted game default). Override per
# process; never commit a key.
CLAUDE_RUNNERS = frozenset({"cli", "api", "xai"})


def resolve_claude_runner(raw: str | None) -> str:
    """Return `cli`, `api`, or `xai`. `None` (unset) → `cli`; empty or anything else → ValueError."""
    if raw is None:
        return "cli"
    normalized = raw.strip().lower()
    if normalized in CLAUDE_RUNNERS:
        return normalized
    raise ValueError(
        f"STOCK_DESK_CLAUDE_RUNNER must be 'cli', 'api', or 'xai', got {raw!r}"
    )


CLAUDE_RUNNER = resolve_claude_runner(
    os.environ["STOCK_DESK_CLAUDE_RUNNER"] if "STOCK_DESK_CLAUDE_RUNNER" in os.environ else None
)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_API_URL = os.environ.get(
    "STOCK_DESK_ANTHROPIC_API_URL", "https://api.anthropic.com/v1/messages"
)
ANTHROPIC_VERSION = os.environ.get("STOCK_DESK_ANTHROPIC_VERSION", "2023-06-01")
# Explicit Messages API model IDs for CLI aliases like "sonnet" / "opus".
# Anthropic retires old IDs: https://platform.claude.com/docs/en/about-claude/model-deprecations
ANTHROPIC_MODEL = os.environ.get("STOCK_DESK_ANTHROPIC_MODEL", "claude-sonnet-5-6")
ANTHROPIC_OPUS_MODEL = os.environ.get("STOCK_DESK_ANTHROPIC_OPUS_MODEL", "claude-opus-5-6")
# A ceiling, not a target. Current models always think, and thinking counts toward this limit.
ANTHROPIC_MAX_TOKENS = int(os.environ.get("STOCK_DESK_ANTHROPIC_MAX_TOKENS", "16000"))

XAI_API_KEY = os.environ.get("XAI_API_KEY", "")
XAI_API_URL = os.environ.get(
    "STOCK_DESK_XAI_API_URL", "https://api.x.ai/v1/chat/completions"
)
# Explicit xAI model IDs for CLI aliases like "sonnet" / "opus".
XAI_MODEL = os.environ.get("STOCK_DESK_XAI_MODEL", "grok-4-fast-reasoning")
XAI_OPUS_MODEL = os.environ.get("STOCK_DESK_XAI_OPUS_MODEL", "grok-4")

FINNHUB_API_KEY = os.environ.get("FINNHUB_API_KEY", "")
FRED_API_KEY = os.environ.get("FRED_API_KEY", "")
SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT", "")
