# MT5 Trading Bot

This project runs an ICT/SMC-style trading workflow from Python and uses the
official `MetaTrader5` Python package for terminal connectivity when that
package is available. If the package or terminal is unavailable, the backtest
engine falls back to deterministic synthetic data for offline verification.

## What It Does

- Loads strategy, risk, and session settings from `config/`
- Connects to a running MetaTrader 5 terminal through the official Python API
- Falls back to deterministic synthetic data for offline backtests when MT5 is unavailable
- Generates execution signals from the multi-timeframe strategy modules in `src/strategy/`

## Live MT5 Setup

1. Install the `MetaTrader5` Python package in a supported environment.
2. Open the MetaTrader 5 desktop terminal and log into the target account.
3. Enable the symbols you want to trade in Market Watch.
4. Run the bot from the repository root.

No custom bridge EA is required.

## Run A Backtest

From the repository root:

```bash
python3 -m src.main --config config --backtest --symbol US30 --days 30
```

If MetaTrader 5 is unavailable, the backtest uses offline synthetic data and
still produces a report.

## Current Backtest Snapshot

Source: offline `US30` 30-day run using the command above with synthetic fallback data.

- Period: `2026-03-01 19:52:00` to `2026-03-31 19:51:00`
- Total trades: `0`
- Winners: `0`
- Losers: `0`
- Win rate: `0.0%`
- Gross profit: `0.0 pips`
- Gross loss: `0.0 pips`
- Net result: `0.0 pips`
- Max drawdown: `0.0 pips`
- Profit factor: `N/A`

## Notes On The Metrics

- Profit factor is only meaningful when the sample includes both gains and losses.
- The report shows `N/A` instead of `inf` when there are no losing trades.
- A zero-trade or very small sample is not statistically reliable, so this snapshot should be treated as a sanity check, not a performance claim.
