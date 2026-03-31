"""Fair Value Gap (FVG) detection and tracking.

An FVG occurs when a 3-candle pattern leaves a gap:
- Bullish FVG: candle[i-2].high < candle[i].low (gap between wick of first and third candle)
- Bearish FVG: candle[i-2].low > candle[i].high
"""

import pandas as pd
from dataclasses import dataclass
from typing import List


@dataclass
class FVG:
    type: str  # "bullish" or "bearish"
    top: float  # upper boundary of the gap
    bottom: float  # lower boundary of the gap
    bar_index: int  # index of the middle candle
    datetime: object  # timestamp of the middle candle
    filled: bool = False  # whether price has filled the gap


def detect_fvgs(df: pd.DataFrame, min_gap_pips: float = 3.0,
                pip_size: float = 0.1, max_age_bars: int = 50) -> List[FVG]:
    """Detect Fair Value Gaps in OHLCV data.

    Args:
        df: OHLCV DataFrame
        min_gap_pips: Minimum gap size in pips to qualify
        pip_size: Size of one pip for the instrument
        max_age_bars: Maximum age of FVG to track

    Returns:
        List of FVG objects
    """
    fvgs = []
    min_gap = min_gap_pips * pip_size
    start_idx = max(0, len(df) - max_age_bars) if max_age_bars else 0
    start_idx = max(start_idx, 2)

    for i in range(start_idx, len(df)):
        # Bullish FVG: gap between candle[i-2] high and candle[i] low
        bull_gap = df["low"].iloc[i] - df["high"].iloc[i - 2]
        if bull_gap > min_gap:
            fvg = FVG(
                type="bullish",
                top=df["low"].iloc[i],
                bottom=df["high"].iloc[i - 2],
                bar_index=i - 1,
                datetime=df["datetime"].iloc[i - 1] if "datetime" in df.columns else i - 1,
            )
            # Check if filled by subsequent price action
            if i < len(df) - 1:
                subsequent_lows = df["low"].iloc[i + 1:]
                if len(subsequent_lows) > 0 and subsequent_lows.min() <= fvg.bottom:
                    fvg.filled = True
            fvgs.append(fvg)

        # Bearish FVG: gap between candle[i] high and candle[i-2] low
        bear_gap = df["low"].iloc[i - 2] - df["high"].iloc[i]
        if bear_gap > min_gap:
            fvg = FVG(
                type="bearish",
                top=df["low"].iloc[i - 2],
                bottom=df["high"].iloc[i],
                bar_index=i - 1,
                datetime=df["datetime"].iloc[i - 1] if "datetime" in df.columns else i - 1,
            )
            # Check if filled
            if i < len(df) - 1:
                subsequent_highs = df["high"].iloc[i + 1:]
                if len(subsequent_highs) > 0 and subsequent_highs.max() >= fvg.top:
                    fvg.filled = True
            fvgs.append(fvg)

    return fvgs


def get_unfilled_fvgs(fvgs: List[FVG], fvg_type: str = None) -> List[FVG]:
    """Get unfilled FVGs, optionally filtered by type."""
    result = [f for f in fvgs if not f.filled]
    if fvg_type:
        result = [f for f in result if f.type == fvg_type]
    return result


def get_nearest_fvg(fvgs: List[FVG], price: float, fvg_type: str) -> FVG:
    """Get the nearest unfilled FVG to current price."""
    unfilled = get_unfilled_fvgs(fvgs, fvg_type)
    if not unfilled:
        return None

    def distance(fvg):
        mid = (fvg.top + fvg.bottom) / 2
        return abs(price - mid)

    return min(unfilled, key=distance)
