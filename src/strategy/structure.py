"""Market Structure Shift (MSS) and Change of Character (CHoCH) detection.

MSS: A break of the most recent swing high/low indicating a potential trend change.
CHoCH: The first break of structure against the prevailing trend.

Detection modes:
- candle_close: Requires a candle body close beyond the level
- wick_break: Only requires a wick to breach the level
"""

import pandas as pd
from dataclasses import dataclass
from typing import List, Optional

from src.strategy.bias import find_swing_points


@dataclass
class StructureBreak:
    type: str  # "bullish_mss", "bearish_mss", "bullish_choch", "bearish_choch"
    level: float  # the swing point level that was broken
    break_price: float  # the price that broke the level
    bar_index: int
    datetime: object


def detect_structure_breaks(df: pd.DataFrame, confirmation: str = "candle_close",
                            lookback: int = 20) -> List[StructureBreak]:
    """Detect MSS and CHoCH events.

    Args:
        df: OHLCV DataFrame
        confirmation: "candle_close" or "wick_break"
        lookback: Swing point lookback period

    Returns:
        List of StructureBreak objects
    """
    breaks = []
    lb = max(3, lookback // 4)
    swing_highs, swing_lows = find_swing_points(df, lookback=lb)

    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return breaks

    # Determine the prevailing trend from swing structure
    prev_trend = "neutral"
    if swing_highs[-1][1] > swing_highs[-2][1] and swing_lows[-1][1] > swing_lows[-2][1]:
        prev_trend = "bullish"
    elif swing_highs[-1][1] < swing_highs[-2][1] and swing_lows[-1][1] < swing_lows[-2][1]:
        prev_trend = "bearish"

    for i in range(lookback, len(df)):
        # Get relevant swing points before this bar
        prev_highs = [h for h in swing_highs if h[0] < i]
        prev_lows = [l for l in swing_lows if l[0] < i]

        if not prev_highs or not prev_lows:
            continue

        last_high = prev_highs[-1][1]
        last_low = prev_lows[-1][1]

        # Bullish break: price breaks above swing high
        if confirmation == "candle_close":
            bullish_break = df["close"].iloc[i] > last_high
            bearish_break = df["close"].iloc[i] < last_low
        else:  # wick_break
            bullish_break = df["high"].iloc[i] > last_high
            bearish_break = df["low"].iloc[i] < last_low

        dt = df["datetime"].iloc[i] if "datetime" in df.columns else i

        if bullish_break:
            break_type = "bullish_choch" if prev_trend == "bearish" else "bullish_mss"
            breaks.append(StructureBreak(
                type=break_type,
                level=last_high,
                break_price=df["close"].iloc[i] if confirmation == "candle_close" else df["high"].iloc[i],
                bar_index=i,
                datetime=dt,
            ))

        if bearish_break:
            break_type = "bearish_choch" if prev_trend == "bullish" else "bearish_mss"
            breaks.append(StructureBreak(
                type=break_type,
                level=last_low,
                break_price=df["close"].iloc[i] if confirmation == "candle_close" else df["low"].iloc[i],
                bar_index=i,
                datetime=dt,
            ))

    return breaks


def get_latest_break(breaks: List[StructureBreak],
                     direction: Optional[str] = None) -> Optional[StructureBreak]:
    """Get most recent structure break, optionally filtered by direction ('bullish' or 'bearish')."""
    if direction:
        filtered = [b for b in breaks if direction in b.type]
    else:
        filtered = breaks
    return filtered[-1] if filtered else None
