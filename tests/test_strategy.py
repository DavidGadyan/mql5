"""Unit tests for strategy modules."""

import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

from src.config_loader import (
    load_asset_config, load_risk_config, load_strategy_config,
    StrategyConfig, BiasConfig, LiquidityConfig, StructureConfig, FVGConfig,
    RiskConfig, SessionConfig,
)
from src.strategy.fvg import detect_fvgs, get_unfilled_fvgs, get_nearest_fvg
from src.strategy.bias import find_swing_points, detect_bias
from src.strategy.liquidity import detect_sweeps, get_latest_sweep
from src.strategy.structure import detect_structure_breaks, get_latest_break
from src.risk_manager import RiskManager
from src.session_filter import SessionFilter


def _make_ohlcv(n: int = 100, trend: str = "up", volatility: float = 1.0,
                base_price: float = 100.0) -> pd.DataFrame:
    """Generate synthetic OHLCV data for testing."""
    np.random.seed(42)
    dates = [datetime(2024, 1, 1) + timedelta(minutes=i * 15) for i in range(n)]

    prices = [base_price]
    for i in range(1, n):
        if trend == "up":
            drift = 0.05
        elif trend == "down":
            drift = -0.05
        else:
            drift = 0.0
        change = drift + np.random.randn() * volatility * 0.5
        prices.append(prices[-1] + change)

    data = {
        "datetime": dates,
        "open": [],
        "high": [],
        "low": [],
        "close": [],
        "volume": np.random.randint(100, 1000, n),
    }

    for i, p in enumerate(prices):
        noise = volatility * 0.3
        o = p + np.random.randn() * noise
        c = p + np.random.randn() * noise
        h = max(o, c) + abs(np.random.randn()) * noise
        l = min(o, c) - abs(np.random.randn()) * noise
        data["open"].append(o)
        data["high"].append(h)
        data["low"].append(l)
        data["close"].append(c)

    return pd.DataFrame(data)


def _make_fvg_data() -> pd.DataFrame:
    """Create data with a clear bullish FVG."""
    data = {
        "datetime": [datetime(2024, 1, 1, 0, i) for i in range(5)],
        "open":  [100.0, 100.5, 101.0, 103.0, 104.0],
        "high":  [100.8, 101.0, 101.5, 104.0, 104.5],
        "low":   [99.5,  100.0, 100.5, 102.5, 103.5],
        "close": [100.5, 100.8, 101.2, 103.5, 104.2],
        "volume": [100, 150, 200, 300, 250],
    }
    return pd.DataFrame(data)


# --- Config Tests ---

class TestConfigLoader:
    def test_load_asset_config(self):
        cfg = load_asset_config("config/assets.cfg")
        assert "US30" in cfg.symbols
        assert cfg.htf == "M15"
        assert cfg.setup_tf == "M3"
        assert cfg.entry_tf == "M1"
        assert "london" in cfg.session.enabled_sessions

    def test_load_risk_config(self):
        cfg = load_risk_config("config/risk.cfg")
        assert cfg.mode == "percent"
        assert cfg.risk_percent == 0.25
        assert cfg.max_trades_per_day == 2
        assert cfg.breakeven.enabled is True
        assert cfg.takeprofit.rr_ratio == 2.5

    def test_load_strategy_config(self):
        cfg = load_strategy_config("config/strategy.cfg")
        assert cfg.bias.lookback_bars == 40
        assert cfg.bias.min_confidence == 0.5
        assert cfg.liquidity.swing_lookback == 16
        assert cfg.liquidity.max_age_bars == 18
        assert cfg.structure.confirmation == "wick_break"
        assert cfg.structure.max_age_bars == 10
        assert cfg.fvg.min_gap_pips == 1.0
        assert cfg.fvg.allow_pre_break_bars == 4


# --- FVG Tests ---

class TestFVG:
    def test_detect_bullish_fvg(self):
        df = _make_fvg_data()
        fvgs = detect_fvgs(df, min_gap_pips=0, pip_size=0.1, max_age_bars=10)
        bullish = [f for f in fvgs if f.type == "bullish"]
        assert len(bullish) > 0

    def test_detect_no_fvg_with_high_threshold(self):
        df = _make_fvg_data()
        fvgs = detect_fvgs(df, min_gap_pips=1000, pip_size=0.1)
        assert len(fvgs) == 0

    def test_get_unfilled(self):
        df = _make_fvg_data()
        fvgs = detect_fvgs(df, min_gap_pips=0, pip_size=0.1, max_age_bars=10)
        unfilled = get_unfilled_fvgs(fvgs, "bullish")
        for f in unfilled:
            assert not f.filled

    def test_get_nearest_fvg(self):
        df = _make_fvg_data()
        fvgs = detect_fvgs(df, min_gap_pips=0, pip_size=0.1, max_age_bars=10)
        nearest = get_nearest_fvg(fvgs, 102.0, "bullish")
        if nearest:
            assert nearest.type == "bullish"


# --- Swing Points Tests ---

class TestSwingPoints:
    def test_find_swings(self):
        df = _make_ohlcv(50, trend="up", volatility=2.0)
        highs, lows = find_swing_points(df, lookback=3)
        assert len(highs) > 0
        assert len(lows) > 0

    def test_swing_high_is_local_max(self):
        df = _make_ohlcv(50, trend="up", volatility=2.0)
        highs, _ = find_swing_points(df, lookback=3)
        for idx, price in highs:
            window = df["high"].iloc[max(0, idx - 3):idx + 4]
            assert price == window.max()


# --- Bias Tests ---

class TestBias:
    def test_bullish_bias_on_uptrend(self):
        df = _make_ohlcv(100, trend="up", volatility=1.0)
        bias = detect_bias(df, lookback_bars=50, pip_size=0.1)
        assert bias is not None
        # In an uptrend, bias should lean bullish
        assert bias.direction in ("bullish", "neutral")

    def test_bearish_bias_on_downtrend(self):
        df = _make_ohlcv(100, trend="down", volatility=1.0)
        bias = detect_bias(df, lookback_bars=50, pip_size=0.1)
        assert bias is not None
        assert bias.direction in ("bearish", "neutral")

    def test_insufficient_data(self):
        df = _make_ohlcv(10)
        bias = detect_bias(df, lookback_bars=50)
        assert bias is None


# --- Liquidity Tests ---

class TestLiquidity:
    def test_detect_sweeps(self):
        df = _make_ohlcv(100, trend="up", volatility=3.0)
        sweeps = detect_sweeps(df, swing_lookback=20, min_sweep_pips=0.1, pip_size=0.1)
        # Sweeps may or may not be found depending on random data
        assert isinstance(sweeps, list)

    def test_get_latest_sweep_filtered(self):
        df = _make_ohlcv(100, trend="up", volatility=3.0)
        sweeps = detect_sweeps(df, swing_lookback=20, min_sweep_pips=0.1, pip_size=0.1)
        latest = get_latest_sweep(sweeps, "buy_side")
        if latest:
            assert latest.type == "buy_side"


# --- Structure Tests ---

class TestStructure:
    def test_detect_breaks(self):
        df = _make_ohlcv(100, trend="up", volatility=2.0)
        breaks = detect_structure_breaks(df, confirmation="candle_close", lookback=20)
        assert isinstance(breaks, list)

    def test_wick_break_mode(self):
        df = _make_ohlcv(100, trend="up", volatility=2.0)
        breaks = detect_structure_breaks(df, confirmation="wick_break", lookback=20)
        assert isinstance(breaks, list)

    def test_get_latest_break_filtered(self):
        df = _make_ohlcv(100, trend="up", volatility=2.0)
        breaks = detect_structure_breaks(df, lookback=20)
        latest = get_latest_break(breaks, "bullish")
        if latest:
            assert "bullish" in latest.type


# --- Risk Manager Tests ---

class TestRiskManager:
    def setup_method(self):
        self.config = RiskConfig()
        self.rm = RiskManager(self.config)

    def test_can_trade_initially(self):
        allowed, reason = self.rm.can_trade(10000.0)
        assert allowed is True

    def test_max_trades_per_day(self):
        for _ in range(self.config.max_trades_per_day):
            self.rm.record_trade(100.0, "BUY")
        allowed, reason = self.rm.can_trade(10000.0)
        assert allowed is False
        assert "Max trades" in reason

    def test_max_daily_loss(self):
        self.rm.update_daily_pnl(-500.0)  # way over 2% of 10000
        allowed, reason = self.rm.can_trade(10000.0)
        assert allowed is False
        assert "daily loss" in reason

    def test_breakeven_trigger(self):
        # Entry 100, SL 95, so distance = 5. Trigger at 1R = 105
        assert self.rm.should_move_to_breakeven(100.0, 105.5, 95.0, "BUY") is True
        assert self.rm.should_move_to_breakeven(100.0, 102.0, 95.0, "BUY") is False

    def test_breakeven_sell(self):
        assert self.rm.should_move_to_breakeven(100.0, 94.5, 105.0, "SELL") is True
        assert self.rm.should_move_to_breakeven(100.0, 98.0, 105.0, "SELL") is False


# --- Session Filter Tests ---

class TestSessionFilter:
    def setup_method(self):
        self.config = SessionConfig()
        self.sf = SessionFilter(self.config)

    def test_in_london_session(self):
        london_time = datetime(2024, 1, 15, 10, 0)  # 10:00 UTC
        in_session, name = self.sf.is_in_session(london_time)
        assert in_session is True
        assert name == "london"

    def test_in_ny_session(self):
        ny_time = datetime(2024, 1, 15, 15, 0)  # 15:00 UTC
        in_session, name = self.sf.is_in_session(ny_time)
        assert in_session is True
        assert name == "new_york"

    def test_outside_session(self):
        off_time = datetime(2024, 1, 15, 3, 0)  # 03:00 UTC
        in_session, name = self.sf.is_in_session(off_time)
        assert in_session is False

    def test_spread_check(self):
        assert self.sf.check_spread(10) is True
        assert self.sf.check_spread(50) is False

    def test_can_trade_combined(self):
        ok_time = datetime(2024, 1, 15, 10, 0)
        allowed, _ = self.sf.can_trade(ok_time, current_spread=10)
        assert allowed is True

        allowed, _ = self.sf.can_trade(ok_time, current_spread=100)
        assert allowed is False
