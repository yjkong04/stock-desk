-- Hosted StockDesk game schema (Neon / Postgres).
-- Idempotent: safe to re-run. No secrets. No employer internals.

CREATE TABLE IF NOT EXISTS universe_companies (
    ticker        TEXT PRIMARY KEY,
    issuer_id     TEXT NOT NULL,
    name          TEXT NOT NULL,
    sector        TEXT NOT NULL,
    market_cap    DOUBLE PRECISION NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS slates (
    id              BIGSERIAL PRIMARY KEY,
    session_date    DATE NOT NULL UNIQUE,
    published_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locks_at        TIMESTAMPTZ NOT NULL,
    -- desk.slate.selection_seed is an unsigned 64-bit integer, too large for BIGINT.
    selection_seed  NUMERIC(20, 0) NOT NULL
);

ALTER TABLE slates ALTER COLUMN selection_seed TYPE NUMERIC(20, 0);

CREATE TABLE IF NOT EXISTS slate_cards (
    slate_id          BIGINT NOT NULL REFERENCES slates(id) ON DELETE CASCADE,
    ticker            TEXT NOT NULL,
    issuer_id         TEXT NOT NULL,
    sector            TEXT NOT NULL,
    selection_bucket  TEXT NOT NULL,
    selection_reason  TEXT NOT NULL,
    claude_call       TEXT NOT NULL CHECK (claude_call IN ('beat', 'trail', 'hold')),
    thesis            TEXT NOT NULL,
    evidence_json     JSONB NOT NULL DEFAULT '[]'::jsonb,
    invalidation      TEXT NOT NULL,
    confidence        TEXT NOT NULL CHECK (confidence IN ('low', 'medium', 'high')),
    risks_json        JSONB NOT NULL DEFAULT '[]'::jsonb,
    PRIMARY KEY (slate_id, ticker)
);

ALTER TABLE slate_cards ADD COLUMN IF NOT EXISTS risks_json JSONB NOT NULL DEFAULT '[]'::jsonb;

CREATE TABLE IF NOT EXISTS players (
    id           UUID PRIMARY KEY,
    handle       TEXT UNIQUE,
    email        TEXT UNIQUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    claimed_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS picks (
    player_id       UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    slate_id        BIGINT NOT NULL REFERENCES slates(id) ON DELETE CASCADE,
    ticker          TEXT NOT NULL,
    choice          TEXT NOT NULL CHECK (choice IN ('beat', 'trail', 'hold')),
    allocation_pct  INTEGER NOT NULL DEFAULT 20
                    CHECK (allocation_pct >= 0 AND allocation_pct <= 50 AND allocation_pct % 5 = 0),
    entry_amount    DOUBLE PRECISION NOT NULL,
    locked_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (player_id, slate_id, ticker),
    FOREIGN KEY (slate_id, ticker) REFERENCES slate_cards(slate_id, ticker) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settlements (
    slate_id      BIGINT NOT NULL REFERENCES slates(id) ON DELETE CASCADE,
    ticker        TEXT NOT NULL,
    stock_return  DOUBLE PRECISION NOT NULL,
    sp500_return  DOUBLE PRECISION NOT NULL,
    settled_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (slate_id, ticker)
);

CREATE TABLE IF NOT EXISTS equity_daily (
    player_id               UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    session_date            DATE NOT NULL,
    season_week             TEXT NOT NULL,
    you_value               DOUBLE PRECISION NOT NULL,
    claude_value            DOUBLE PRECISION NOT NULL,
    sp500_value             DOUBLE PRECISION NOT NULL,
    benchmark_remainder_pct INTEGER NOT NULL CHECK (benchmark_remainder_pct BETWEEN 0 AND 100),
    played                  BOOLEAN NOT NULL,
    PRIMARY KEY (player_id, session_date)
);

CREATE TABLE IF NOT EXISTS streaks (
    player_id           UUID PRIMARY KEY REFERENCES players(id) ON DELETE CASCADE,
    current             INTEGER NOT NULL DEFAULT 0,
    best                INTEGER NOT NULL DEFAULT 0,
    last_played_session DATE
);

CREATE TABLE IF NOT EXISTS events (
    id          BIGSERIAL PRIMARY KEY,
    player_id   UUID REFERENCES players(id) ON DELETE SET NULL,
    event_name  TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_picks_slate ON picks (slate_id);
CREATE INDEX IF NOT EXISTS idx_equity_daily_week ON equity_daily (season_week, player_id);
CREATE INDEX IF NOT EXISTS idx_equity_daily_session ON equity_daily (session_date);
CREATE UNIQUE INDEX IF NOT EXISTS idx_players_handle_ci ON players (LOWER(handle));
CREATE UNIQUE INDEX IF NOT EXISTS idx_players_email_ci ON players (LOWER(email));
CREATE INDEX IF NOT EXISTS idx_events_created ON events (created_at);
CREATE INDEX IF NOT EXISTS idx_events_name ON events (event_name, created_at);
