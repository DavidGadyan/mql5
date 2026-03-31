"""Higher-timeframe bias detection using ICT/SMC concepts.

Detects bullish or bearish bias on the HTF (e.g., 15m) by analyzing:
- Swing structure (higher highs/lows vs lower highs/lows)
- Premium/discount zones relative to range
- FVG context (bullish FVGs below price = bullish bias)
"""

import pandas as pd
import numpy as np
from dataclasses import dataclass
from typing import Optional

from src.strategy.fvg import detect_fvgs, FVG


@dataclass
class Bias:
    direction: str  # "bullish", "bearish", or "neutral"
    confidence: float  # 0.0 to 1.0
    zone: str  # "premium", "discount", or "equilibrium"
    swing_high: float
    swing_low: float


def find_swing_points(df: pd.DataFrame, lookback: int = 5) -> tuple:
    """Find swing highs and swing lows.

    Returns:
        (swing_highs, swing_lows) - lists of (index, price) tuples
    """
    highs = []
    lows = []

    for i in range(lookback, len(df) - lookback):
        window_high = df["high"].iloc[i - lookback:i + lookback + 1]
        window_low = df["low"].iloc[i - lookback:i + lookback + 1]

        if df["high"].iloc[i] == window_high.max():
            highs.append((i, df["high"].iloc[i]))
        if df["low"].iloc[i] == window_low.min():
            lows.append((i, df["low"].iloc[i]))

    return highs, lows


def _determine_structure(swing_highs: list, swing_lows: list) -> str:
    """Determine market structure from recent swing points."""
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return "neutral"

    last_hh = swing_highs[-1][1] > swing_highs[-2][1]
    last_hl = swing_lows[-1][1] > swing_lows[-2][1]
    last_lh = swing_highs[-1][1] < swing_highs[-2][1]
    last_ll = swing_lows[-1][1] < swing_lows[-2][1]

    if last_hh and last_hl:
        return "bullish"
    elif last_lh and last_ll:
        return "bearish"
    return "neutral"


def _get_zone(price: float, swing_high: float, swing_low: float) -> str:
    """Determine if price is in premium, discount, or equilibrium."""
    if swing_high == swing_low:
        return "equilibrium"

    range_size = swing_high - swing_low
    midpoint = swing_low + range_size * 0.5
    premium_threshold = swing_low + range_size * 0.7
    discount_threshold = swing_low + range_size * 0.3

    if price >= premium_threshold:
        return "premium"
    elif price <= discount_threshold:
        return "discount"
    return "equilibrium"


def detect_bias(df: pd.DataFrame, lookback_bars: int = 50,
                use_fvg_context: bool = True,
                use_premium_discount: bool = True,
                pip_size: float = 0.1) -> Optional[Bias]:
    """Detect HTF bias from OHLCV data.

    Args:
        df: OHLCV DataFrame with columns [datetime, open, high, low, close, volume]
        lookback_bars: Number of bars for swing point detection
        use_fvg_context: Whether to incorporate FVG analysis
        use_premium_discount: Whether to use premium/discount zone analysis
        pip_size: Size of one pip for the instrument

    Returns:
        Bias object or None if insufficient data
    """
    if len(df) < lookback_bars:
        return None

    recent = df.tail(lookback_bars).reset_index(drop=True)
    swing_lookback = max(3, lookback_bars // 10)
    swing_highs, swing_lows = find_swing_points(recent, lookback=swing_lookback)

    if not swing_highs or not swing_lows:
        return None

    structure = _determine_structure(swing_highs, swing_lows)
    current_price = recent["close"].iloc[-1]
    range_high = max(h[1] for h in swing_highs[-3:]) if len(swing_highs) >= 3 else swing_highs[-1][1]
    range_low = min(l[1] for l in swing_lows[-3:]) if len(swing_lows) >= 3 else swing_lows[-1][1]
    zone = _get_zone(current_price, range_high, range_low)

    confidence = 0.5

    if structure == "bullish":
        confidence += 0.2
    elif structure == "bearish":
        confidence -= 0.2

    if use_premium_discount:
        if structure == "bullish" and zone == "discount":
            confidence += 0.15
        elif structure == "bearish" and zone == "premium":
            confidence -= 0.15

    if use_fvg_context:
        fvgs = detect_fvgs(recent, min_gap_pips=0, pip_size=pip_size)
        bullish_fvgs = sum(1 for f in fvgs if f.type == "bullish" and not f.filled)
        bearish_fvgs = sum(1 for f in fvgs if f.type == "bearish" and not f.filled)
        if bullish_fvgs > bearish_fvgs:
            confidence += 0.1
        elif bearish_fvgs > bullish_fvgs:
            confidence -= 0.1

    confidence = max(0.0, min(1.0, confidence))

    if confidence >= 0.55:
        direction = "bullish"
    elif confidence <= 0.45:
        direction = "bearish"
    else:
        direction = "neutral"

    return Bias(
        direction=direction,
        confidence=confidence,
        zone=zone,
        swing_high=range_high,
        swing_low=range_low,
    )
