"""Backtesting engine for the strategy stack.

Uses the official MetaTrader 5 Python API when available and falls back to
deterministic synthetic market data when the terminal or package is unavailable.
"""

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional

import numpy as np
import pandas as pd

from src.config_loader import AssetConfig, RiskConfig, StrategyConfig
from src.mt5_connector import MT5Connector, TIMEFRAME_MAP
from src.strategy.signal import generate_signal

logger = logging.getLogger(__name__)

MAX_BACKTEST_BARS = 50000

SYNTHETIC_BASE_PRICES = {
    "US30": 39500.0,
    "XAUUSD": 2350.0,
    "EURUSD": 1.0850,
    "GBPUSD": 1.2650,
    "USDJPY": 151.50,
}

SYNTHETIC_VOLATILITY = {
    "US30": 55.0,
    "XAUUSD": 4.5,
    "EURUSD": 0.0018,
    "GBPUSD": 0.0022,
    "USDJPY": 0.25,
}


@dataclass
class BacktestTrade:
    entry_time: datetime
    exit_time: Optional[datetime] = None
    direction: str = ""
    entry_price: float = 0.0
    exit_price: float = 0.0
    sl: float = 0.0
    tp: float = 0.0
    lot_size: float = 0.01
    pnl: float = 0.0
    pnl_pips: float = 0.0
    reason: str = ""
    exit_reason: str = ""


@dataclass
class BacktestResult:
    symbol: str
    period_start: datetime
    period_end: datetime
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    breakeven_trades: int = 0
    gross_profit_pips: float = 0.0
    gross_loss_pips: float = 0.0
    total_pnl_pips: float = 0.0
    avg_trade_pips: float = 0.0
    expectancy_pips: float = 0.0
    max_drawdown_pips: float = 0.0
    win_rate: float = 0.0
    avg_win_pips: float = 0.0
    avg_loss_pips: float = 0.0
    payoff_ratio: Optional[float] = None
    profit_factor: Optional[float] = None
    trades: List[BacktestTrade] = field(default_factory=list)


def _fetch_historical_data(connector: Optional[MT5Connector], symbol: str,
                           timeframe: str, days: int) -> Optional[pd.DataFrame]:
    """Fetch historical bars from MT5 or generate deterministic synthetic data."""
    tf_minutes = TIMEFRAME_MAP.get(timeframe)
    if tf_minutes is None:
        logger.error("Unsupported timeframe: %s", timeframe)
        return None

    bar_count = max(200, min((days * 24 * 60) // tf_minutes, MAX_BACKTEST_BARS))
    if connector is not None:
        bars = connector.get_bars(symbol, timeframe, bar_count)
        if bars is not None and not bars.empty:
            logger.info("Loaded %d %s bars for %s from MetaTrader 5", len(bars), timeframe, symbol)
            return bars

    logger.info(
        "Using synthetic %s data for %s (%d bars)",
        timeframe,
        symbol,
        bar_count,
    )
    return _generate_synthetic_bars(symbol, tf_minutes, bar_count)


def _generate_synthetic_bars(symbol: str, tf_minutes: int, count: int) -> pd.DataFrame:
    """Generate deterministic OHLCV data for offline backtests."""
    seed_input = f"{symbol}:{tf_minutes}:{count}".encode("utf-8")
    seed = int(hashlib.sha256(seed_input).hexdigest()[:16], 16) % (2 ** 32)
    rng = np.random.default_rng(seed)

    base_price = SYNTHETIC_BASE_PRICES.get(symbol, 100.0)
    volatility = SYNTHETIC_VOLATILITY.get(symbol, 1.0)
    end_time = datetime.utcnow().replace(second=0, microsecond=0)
    datetimes = [
        end_time - timedelta(minutes=tf_minutes * (count - idx - 1))
        for idx in range(count)
    ]

    prices = [base_price]
    phase_length = max(30, count // 7)
    direction = 1.0

    for idx in range(1, count):
        if idx % phase_length == 0:
            direction *= -1.0

        drift = direction * volatility * 0.06
        noise = rng.normal(0.0, volatility * 0.14)

        if idx % phase_length in (phase_length - 3, phase_length - 2):
            drift = -direction * volatility * 0.35
        elif idx % 47 == 0:
            drift = direction * volatility * 0.45

        prices.append(max(0.0001, prices[-1] + drift + noise))

    rows = []
    candle_spread = volatility * 0.14
    for idx, price in enumerate(prices):
        open_price = price + rng.normal(0.0, candle_spread * 0.25)
        close_price = price + rng.normal(0.0, candle_spread * 0.25)
        wick_high = abs(rng.normal(0.0, candle_spread * 0.65))
        wick_low = abs(rng.normal(0.0, candle_spread * 0.65))

        if idx % phase_length == phase_length - 2:
            wick_high *= 2.2
        if idx % phase_length == phase_length - 1:
            wick_low *= 2.2

        high_price = max(open_price, close_price) + wick_high
        low_price = min(open_price, close_price) - wick_low

        rows.append(
            {
                "datetime": datetimes[idx],
                "open": round(float(open_price), 5),
                "high": round(float(high_price), 5),
                "low": round(float(low_price), 5),
                "close": round(float(close_price), 5),
                "volume": int(rng.integers(100, 5000)),
            }
        )

    return pd.DataFrame(rows)


def _simulate_trade(trade: BacktestTrade, bars: pd.DataFrame,
                    start_idx: int, pip_size: float) -> BacktestTrade:
    """Simulate a trade forward through bars until SL, TP, or end of data."""
    for i in range(start_idx, len(bars)):
        high = bars["high"].iloc[i]
        low = bars["low"].iloc[i]

        if trade.direction == "BUY":
            # Check SL hit
            if low <= trade.sl:
                trade.exit_price = trade.sl
                trade.exit_time = bars["datetime"].iloc[i]
                trade.exit_reason = "SL"
                break
            # Check TP hit
            if high >= trade.tp:
                trade.exit_price = trade.tp
                trade.exit_time = bars["datetime"].iloc[i]
                trade.exit_reason = "TP"
                break
        else:  # SELL
            if high >= trade.sl:
                trade.exit_price = trade.sl
                trade.exit_time = bars["datetime"].iloc[i]
                trade.exit_reason = "SL"
                break
            if low <= trade.tp:
                trade.exit_price = trade.tp
                trade.exit_time = bars["datetime"].iloc[i]
                trade.exit_reason = "TP"
                break
    else:
        # End of data - close at last bar
        trade.exit_price = bars["close"].iloc[-1]
        trade.exit_time = bars["datetime"].iloc[-1]
        trade.exit_reason = "EOD"

    if trade.direction == "BUY":
        trade.pnl_pips = (trade.exit_price - trade.entry_price) / pip_size
    else:
        trade.pnl_pips = (trade.entry_price - trade.exit_price) / pip_size

    trade.pnl = trade.pnl_pips * trade.lot_size
    return trade


def run_backtest(symbol: str, days: int, asset_cfg: AssetConfig,
                 risk_cfg: RiskConfig, strategy_cfg: StrategyConfig,
                 pip_size: float) -> BacktestResult:
    """Run a full backtest on historical data.

    Connects to MetaTrader 5 when available, otherwise uses deterministic
    synthetic bars for offline verification.
    """
    connector = MT5Connector(timeout=1.0)
    connected = connector.connect(retries=1, quiet=True)
    if not connected:
        logger.info("MetaTrader 5 unavailable, running offline backtest with synthetic data")
        connector = None

    try:
        # Fetch all timeframe data
        htf_data = _fetch_historical_data(connector, symbol, asset_cfg.htf, days)
        setup_data = _fetch_historical_data(connector, symbol, asset_cfg.setup_tf, days)
        entry_data = _fetch_historical_data(connector, symbol, asset_cfg.entry_tf, days)
    finally:
        if connector is not None:
            connector.disconnect()

    if htf_data is None or setup_data is None or entry_data is None:
        logger.error("Failed to fetch historical data for backtest")
        return None

    logger.info("Backtest data loaded: HTF=%d bars, Setup=%d bars, Entry=%d bars",
                len(htf_data), len(setup_data), len(entry_data))

    # Sliding window simulation
    trades = []
    window_size = max(strategy_cfg.bias.lookback_bars, 100)
    in_trade = False
    current_trade = None

    # Iterate over entry timeframe bars
    for i in range(window_size, len(entry_data)):
        entry_time = entry_data["datetime"].iloc[i]

        # Get corresponding windows for each timeframe
        htf_window = htf_data[htf_data["datetime"] <= entry_time].tail(window_size)
        setup_window = setup_data[setup_data["datetime"] <= entry_time].tail(window_size)
        entry_window = entry_data.iloc[max(0, i - window_size):i + 1].reset_index(drop=True)

        if len(htf_window) < 30 or len(setup_window) < 30 or len(entry_window) < 30:
            continue

        # If in a trade, check exit conditions on entry TF
        if in_trade and current_trade:
            bar = entry_data.iloc[i]
            if current_trade.direction == "BUY":
                if bar["low"] <= current_trade.sl:
                    current_trade.exit_price = current_trade.sl
                    current_trade.exit_time = entry_time
                    current_trade.exit_reason = "SL"
                    current_trade.pnl_pips = (current_trade.exit_price - current_trade.entry_price) / pip_size
                    trades.append(current_trade)
                    in_trade = False
                    continue
                elif bar["high"] >= current_trade.tp:
                    current_trade.exit_price = current_trade.tp
                    current_trade.exit_time = entry_time
                    current_trade.exit_reason = "TP"
                    current_trade.pnl_pips = (current_trade.exit_price - current_trade.entry_price) / pip_size
                    trades.append(current_trade)
                    in_trade = False
                    continue
            else:
                if bar["high"] >= current_trade.sl:
                    current_trade.exit_price = current_trade.sl
                    current_trade.exit_time = entry_time
                    current_trade.exit_reason = "SL"
                    current_trade.pnl_pips = (current_trade.entry_price - current_trade.exit_price) / pip_size
                    trades.append(current_trade)
                    in_trade = False
                    continue
                elif bar["low"] <= current_trade.tp:
                    current_trade.exit_price = current_trade.tp
                    current_trade.exit_time = entry_time
                    current_trade.exit_reason = "TP"
                    current_trade.pnl_pips = (current_trade.entry_price - current_trade.exit_price) / pip_size
                    trades.append(current_trade)
                    in_trade = False
                    continue
            continue  # Skip signal generation while in trade

        # Generate signal
        signal = generate_signal(
            htf_window.reset_index(drop=True),
            setup_window.reset_index(drop=True),
            entry_window,
            strategy_cfg,
            pip_size=pip_size,
        )

        if signal is None:
            continue

        # Calculate trade params
        entry_price = entry_data["close"].iloc[i]
        sl_distance = abs(entry_price - signal.suggested_sl)
        rr_ratio = risk_cfg.takeprofit.rr_ratio
        if signal.direction == "BUY":
            tp_price = entry_price + sl_distance * rr_ratio
        else:
            tp_price = entry_price - sl_distance * rr_ratio

        current_trade = BacktestTrade(
            entry_time=entry_time,
            direction=signal.direction,
            entry_price=entry_price,
            sl=signal.suggested_sl,
            tp=tp_price,
            lot_size=risk_cfg.fixed_lot,
            reason=signal.reason,
        )
        in_trade = True

    # Close any remaining open trade
    if in_trade and current_trade:
        current_trade.exit_price = entry_data["close"].iloc[-1]
        current_trade.exit_time = entry_data["datetime"].iloc[-1]
        current_trade.exit_reason = "EOD"
        if current_trade.direction == "BUY":
            current_trade.pnl_pips = (current_trade.exit_price - current_trade.entry_price) / pip_size
        else:
            current_trade.pnl_pips = (current_trade.entry_price - current_trade.exit_price) / pip_size
        trades.append(current_trade)

    # Calculate statistics
    result = _calculate_stats(trades, symbol, entry_data)
    _print_report(result)
    return result


def _calculate_stats(trades: List[BacktestTrade], symbol: str,
                     data: pd.DataFrame) -> BacktestResult:
    """Calculate backtest performance statistics."""
    result = BacktestResult(
        symbol=symbol,
        period_start=data["datetime"].iloc[0],
        period_end=data["datetime"].iloc[-1],
        trades=trades,
        total_trades=len(trades),
    )

    if not trades:
        return result

    pnls = [t.pnl_pips for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    breakevens = [p for p in pnls if p == 0]

    result.winning_trades = len(wins)
    result.losing_trades = len(losses)
    result.breakeven_trades = len(breakevens)
    result.total_pnl_pips = sum(pnls)
    result.gross_profit_pips = sum(wins) if wins else 0.0
    result.gross_loss_pips = abs(sum(losses)) if losses else 0.0
    result.win_rate = len(wins) / len(trades) * 100 if trades else 0
    result.avg_win_pips = np.mean(wins) if wins else 0
    result.avg_loss_pips = np.mean(losses) if losses else 0
    result.avg_trade_pips = np.mean(pnls) if pnls else 0
    result.expectancy_pips = result.avg_trade_pips

    if result.avg_loss_pips < 0:
        result.payoff_ratio = result.avg_win_pips / abs(result.avg_loss_pips) if wins else 0.0

    if result.gross_loss_pips > 0:
        result.profit_factor = result.gross_profit_pips / result.gross_loss_pips

    # Max drawdown
    cumulative = np.cumsum(pnls)
    peak = np.maximum.accumulate(cumulative)
    drawdown = peak - cumulative
    result.max_drawdown_pips = np.max(drawdown) if len(drawdown) > 0 else 0

    return result


def _print_report(result: BacktestResult):
    """Print backtest results to console."""
    profit_factor_text = f"{result.profit_factor:.2f}" if result.profit_factor is not None else "N/A"
    payoff_ratio_text = f"{result.payoff_ratio:.2f}" if result.payoff_ratio is not None else "N/A"

    logger.info("=" * 60)
    logger.info("BACKTEST REPORT: %s", result.symbol)
    logger.info("Period: %s to %s", result.period_start, result.period_end)
    logger.info("-" * 60)
    logger.info("Total Trades:     %d", result.total_trades)
    logger.info("Winning Trades:   %d", result.winning_trades)
    logger.info("Losing Trades:    %d", result.losing_trades)
    logger.info("Breakeven Trades: %d", result.breakeven_trades)
    logger.info("Win Rate:         %.1f%%", result.win_rate)
    logger.info("Gross Profit:     %.1f pips", result.gross_profit_pips)
    logger.info("Gross Loss:       %.1f pips", result.gross_loss_pips)
    logger.info("Total P&L:        %.1f pips", result.total_pnl_pips)
    logger.info("Avg Trade:        %.1f pips", result.avg_trade_pips)
    logger.info("Expectancy:       %.1f pips/trade", result.expectancy_pips)
    logger.info("Avg Win:          %.1f pips", result.avg_win_pips)
    logger.info("Avg Loss:         %.1f pips", result.avg_loss_pips)
    logger.info("Payoff Ratio:     %s", payoff_ratio_text)
    logger.info("Profit Factor:    %s", profit_factor_text)
    logger.info("Max Drawdown:     %.1f pips", result.max_drawdown_pips)

    if result.profit_factor is None and result.winning_trades > 0 and result.losing_trades == 0:
        logger.info("Note:             Profit factor is N/A because the sample has no losing trades.")
    if result.total_trades < 30:
        logger.info("Sample Quality:   Limited sample size; treat results as preliminary.")

    logger.info("=" * 60)

    if result.trades:
        logger.info("\nTrade Log:")
        for i, t in enumerate(result.trades, 1):
            logger.info("  #%d %s %s @ %.5f -> %.5f | %.1f pips | %s | %s",
                         i, t.direction, result.symbol, t.entry_price,
                         t.exit_price, t.pnl_pips, t.exit_reason, t.reason[:60])
