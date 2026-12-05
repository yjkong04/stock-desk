# Application Scope

The application has four primary functional areas. This is the detailed functional spec;
`docs/PROJECT_STATUS.md` tracks what's actually built, `docs/roadmap.md` tracks phase sequencing.

## A. Stock Discovery

Allow screening of US-listed equities on configurable criteria — never hardcoded:

- Market capitalization, revenue growth, earnings growth, profit margins, ROE, ROIC, free cash
  flow, debt-to-equity.
- P/E, P/S, P/FCF.
- Historical stock returns, volatility, relative performance against market benchmarks.

Users combine filters, e.g.: positive revenue growth + positive FCF + healthy operating margins
+ manageable debt + reasonable valuation + strong historical performance.

## B. Individual Stock Analysis

Each stock gets a dedicated research page with:

**Company Overview** — name, ticker, industry, sector, market cap, business description, exchange.

**Historical Performance** — price history, dividend-adjusted total returns where available,
performance over multiple periods, comparison against S&P 500, moving averages, historical
volatility, max drawdown.

**Fundamental Analysis** — see `docs/scoring_methodology.md` for the ratio categories (growth,
profitability, financial health, valuation) and how they roll into a composite score. Show
historical trends, not just the latest snapshot. Clearly distinguish reported figures,
calculated ratios, and estimated/forecast figures — never silently substitute missing values.

**Qualitative Research** — space to record competitive advantages, industry trends, business
model, management quality, growth drivers, major risks, investment thesis, and reasons the
thesis might be wrong. Any future AI-generated summary must link back to sources and distinguish
fact from interpretation.

## C. Quantitative Prediction

See `docs/modeling_methodology.md` for the live modeling status, features, and validation rules.
This section is the stable target shape the modeling work is building toward.

The objective is never a false-precision point price. It's estimating potential future returns,
probability distributions, downside risk, upside scenarios, and uncertainty around the forecast.

**Configurable horizons** (defaults): short-term (1 month), medium-term (3–12 months), long-term
(1–5 years).

**Potential model inputs** — justify every feature, don't include one just because it's
available:
- Price/market: historical returns, moving averages, momentum, volume, volatility, relative strength.
- Fundamental: revenue/earnings growth, margins, ROIC, FCF, valuation ratios, debt metrics.
- Market context: S&P 500 performance, sector performance, interest rates, Treasury yields,
  market volatility, relevant macro indicators.

**Model progression** — start simple, add complexity only when justified: historical-average
baseline → linear regression → regularized regression (Ridge/Lasso) → Random Forest → gradient
boosting (XGBoost/LightGBM) → anything further only with a stated reason. Never start with deep
learning. Compare every model against historical average, buy-and-hold, and the relevant
benchmark.

**Forecast output**, per stock and horizon: expected return, median estimated return, optimistic
/ base / pessimistic scenarios, prediction interval, estimated volatility, downside risk, model
evaluation metrics, forecast generation date. Use probabilistic forecasts over single points
where appropriate. Never represent outputs as guaranteed returns.

## D. Portfolio Management

Manual entry or import of holdings: ticker, shares, average purchase price, current market
value, allocation, unrealized gain/loss, historical performance, sector allocation, individual
concentration, volatility, max drawdown, correlation between holdings. Benchmark against the
S&P 500.

**Portfolio Risk Analysis** — concentration risk, sector exposure, correlation risk, volatility,
drawdowns, individual-company exposure. Owning multiple stocks is not automatically diversification.

**Portfolio Optimization** (later) — mean-variance optimization, risk-adjusted returns, efficient
frontiers, max-Sharpe and min-volatility portfolios. Treat every optimizer output as a
hypothetical allocation, not a guaranteed-optimal one. Include transaction costs, estimation
uncertainty, and practical constraints. Never auto-execute trades.
