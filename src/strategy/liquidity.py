"""Liquidity sweep detection.

Detects when price sweeps beyond swing highs (buy-side liquidity) or
swing lows (sell-side liquidity) and then reverses.
"""

import pandas as pd
from dataclasses import dataclass
from typing import List, Optional

from src.strategy.bias import find_swing_points


@dataclass
class LiquiditySweep:
    type: str  # "buy_side" (swept high) or "sell_side" (swept low)
    level: float  # the liquidity level that was swept
    sweep_price: float  # how far price went beyond the level
    bar_index: int
    datetime: object


def detect_sweeps(df: pd.DataFrame, swing_lookback: int = 20,
                  min_sweep_pips: float = 5.0,
                  pip_size: float = 0.1) -> List[LiquiditySweep]:
    """Detect liquidity sweeps in OHLCV data.

    A buy-side sweep: price takes out a swing high then closes below it.
    A sell-side sweep: price takes out a swing low then closes above it.

    Args:
        df: OHLCV DataFrame
        swing_lookback: Lookback for swing point detection
        min_sweep_pips: Minimum pips beyond the level to count as a sweep
        pip_size: Size of one pip

    Returns:
        List of LiquiditySweep objects
    """
    sweeps = []
    lb = max(3, swing_lookback // 4)
    swing_highs, swing_lows = find_swing_points(df, lookback=lb)
    min_sweep = min_sweep_pips * pip_size

    for i in range(swing_lookback, len(df)):
        # Check buy-side liquidity sweeps (price goes above swing high then closes below)
        relevant_highs = [h for h in swing_highs if h[0] < i - 1]
        if relevant_highs:
            recent_high = max(relevant_highs, key=lambda x: x[1])
            high_level = recent_high[1]

            if (df["high"].iloc[i] > high_level + min_sweep and
                    df["close"].iloc[i] < high_level):
                sweeps.append(LiquiditySweep(
                    type="buy_side",
                    level=high_level,
                    sweep_price=df["high"].iloc[i],
                    bar_index=i,
                    datetime=df["datetime"].iloc[i] if "datetime" in df.columns else i,
                ))

        # Check sell-side liquidity sweeps (price goes below swing low then closes above)
        relevant_lows = [l for l in swing_lows if l[0] < i - 1]
        if relevant_lows:
            recent_low = min(relevant_lows, key=lambda x: x[1])
            low_level = recent_low[1]

            if (df["low"].iloc[i] < low_level - min_sweep and
                    df["close"].iloc[i] > low_level):
                sweeps.append(LiquiditySweep(
                    type="sell_side",
                    level=low_level,
                    sweep_price=df["low"].iloc[i],
                    bar_index=i,
                    datetime=df["datetime"].iloc[i] if "datetime" in df.columns else i,
                ))

    return sweeps


def get_latest_sweep(sweeps: List[LiquiditySweep],
                     sweep_type: Optional[str] = None) -> Optional[LiquiditySweep]:
    """Get the most recent sweep, optionally filtered by type."""
    filtered = sweeps if not sweep_type else [s for s in sweeps if s.type == sweep_type]
    return filtered[-1] if filtered else None
