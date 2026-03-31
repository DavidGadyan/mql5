"""Signal generator combining all ICT/SMC strategy modules.

Produces a trade signal only when ALL conditions align:
1. HTF bias established (bullish or bearish)
2. Liquidity sweep detected in the right direction
3. MSS/CHoCH confirmed on lower timeframe
4. Fresh (unfilled) FVG available for entry
"""

import logging
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from src.config_loader import StrategyConfig
from src.strategy.bias import detect_bias
from src.strategy.liquidity import detect_sweeps, get_latest_sweep
from src.strategy.structure import detect_structure_breaks
from src.strategy.fvg import detect_fvgs, get_nearest_fvg

logger = logging.getLogger(__name__)


@dataclass
class TradeSignal:
    direction: str  # "BUY" or "SELL"
    entry_zone_top: float  # FVG top (limit entry area)
    entry_zone_bottom: float  # FVG bottom
    suggested_sl: float
    bias_confidence: float
    reason: str


def generate_signal(htf_df: pd.DataFrame, setup_df: pd.DataFrame,
                    entry_df: pd.DataFrame, config: StrategyConfig,
                    pip_size: float = 0.1,
                    max_signal_age_bars: int = 5) -> Optional[TradeSignal]:
    """Evaluate all strategy conditions and generate a signal if aligned.

    Args:
        htf_df: Higher timeframe OHLCV data (e.g., 15m)
        setup_df: Setup timeframe data (e.g., 3m)
        entry_df: Entry timeframe data (e.g., 1m)
        config: Strategy configuration
        pip_size: Pip size for the instrument
        max_signal_age_bars: Maximum bars since sweep/break for signal validity

    Returns:
        TradeSignal if all conditions align, None otherwise
    """
    # Step 1: Determine HTF bias
    bias = detect_bias(
        htf_df,
        lookback_bars=config.bias.lookback_bars,
        use_fvg_context=config.bias.use_fvg_context,
        use_premium_discount=config.bias.use_premium_discount,
        pip_size=pip_size,
    )

    min_confidence = getattr(config.bias, "min_confidence", 0.50)
    if bias is None or bias.direction == "neutral":
        logger.debug("No clear HTF bias detected")
        return None
    if bias.confidence < min_confidence:
        logger.debug("Bias confidence too low: %.2f < %.2f", bias.confidence, min_confidence)
        return None

    logger.debug("HTF bias: %s (confidence: %.2f, zone: %s)",
                 bias.direction, bias.confidence, bias.zone)

    # Step 2: Check for liquidity sweep on setup timeframe
    sweeps = detect_sweeps(
        setup_df,
        swing_lookback=config.liquidity.swing_lookback,
        min_sweep_pips=config.liquidity.min_sweep_pips,
        pip_size=pip_size,
    )

    current_setup_price = setup_df["close"].iloc[-1]
    if bias.direction == "bullish":
        expected_sweep = "sell_side"  # Sweep lows before going up
        sweep_candidates = [
            sweep for sweep in sweeps
            if sweep.type == expected_sweep and sweep.sweep_price < current_setup_price
        ]
    else:
        expected_sweep = "buy_side"  # Sweep highs before going down
        sweep_candidates = [
            sweep for sweep in sweeps
            if sweep.type == expected_sweep and sweep.sweep_price > current_setup_price
        ]

    sweep_max_age = getattr(config.liquidity, "max_age_bars", max_signal_age_bars * 3)
    latest_sweep = None
    for candidate in reversed(sweep_candidates):
        bars_since_sweep = len(setup_df) - 1 - candidate.bar_index
        if bars_since_sweep <= sweep_max_age:
            latest_sweep = candidate
            break

    if latest_sweep is None:
        logger.debug("No %s liquidity sweep found", expected_sweep)
        return None

    logger.debug("Liquidity sweep: %s at %.5f", latest_sweep.type, latest_sweep.level)

    # Step 3: Check for MSS/CHoCH on entry timeframe
    breaks = detect_structure_breaks(
        entry_df,
        confirmation=config.structure.confirmation,
        lookback=config.liquidity.swing_lookback,
    )

    if bias.direction == "bullish":
        structure_candidates = [b for b in breaks if "bullish" in b.type]
    else:
        structure_candidates = [b for b in breaks if "bearish" in b.type]

    structure_break = None
    structure_max_age = getattr(config.structure, "max_age_bars", max_signal_age_bars)
    for candidate in reversed(structure_candidates):
        bars_since_break = len(entry_df) - 1 - candidate.bar_index
        if bars_since_break <= structure_max_age:
            structure_break = candidate
            break

    if structure_break is None:
        logger.debug("No %s structure break on entry TF", bias.direction)
        return None

    # Check break is recent
    bars_since_break = len(entry_df) - 1 - structure_break.bar_index
    logger.debug("Structure break: %s at %.5f", structure_break.type, structure_break.level)

    # Step 4: Find fresh FVG on entry timeframe after the structure break
    fvgs = detect_fvgs(
        entry_df,
        min_gap_pips=config.fvg.min_gap_pips,
        pip_size=pip_size,
        max_age_bars=config.fvg.max_age_bars,
    )

    # Filter FVGs that appeared after the structure break
    current_price = entry_df["close"].iloc[-1]
    allow_pre_break_bars = getattr(config.fvg, "allow_pre_break_bars", 0)
    min_fvg_bar_index = max(0, structure_break.bar_index - allow_pre_break_bars)
    if bias.direction == "bullish":
        post_break_fvgs = [f for f in fvgs if f.type == "bullish"
                           and not f.filled
                           and f.bar_index >= min_fvg_bar_index]
        entry_fvg = get_nearest_fvg(post_break_fvgs, current_price, "bullish") if post_break_fvgs else None
    else:
        post_break_fvgs = [f for f in fvgs if f.type == "bearish"
                           and not f.filled
                           and f.bar_index >= min_fvg_bar_index]
        entry_fvg = get_nearest_fvg(post_break_fvgs, current_price, "bearish") if post_break_fvgs else None

    if entry_fvg is None:
        logger.debug("No fresh %s FVG after structure break", bias.direction)
        return None

    logger.debug("Entry FVG: %s [%.5f - %.5f]", entry_fvg.type, entry_fvg.bottom, entry_fvg.top)

    # Build signal
    if bias.direction == "bullish":
        direction = "BUY"
        suggested_sl = latest_sweep.sweep_price - (2 * pip_size)
        if suggested_sl >= current_price:
            logger.debug("Invalid long stop loss above or at entry price")
            return None
        reason = (f"Long setup: HTF bullish bias ({bias.confidence:.0%}), "
                  f"sell-side sweep at {latest_sweep.level:.5f}, "
                  f"{structure_break.type} at {structure_break.level:.5f}, "
                  f"bullish FVG [{entry_fvg.bottom:.5f}-{entry_fvg.top:.5f}]")
    else:
        direction = "SELL"
        suggested_sl = latest_sweep.sweep_price + (2 * pip_size)
        if suggested_sl <= current_price:
            logger.debug("Invalid short stop loss below or at entry price")
            return None
        reason = (f"Short setup: HTF bearish bias ({bias.confidence:.0%}), "
                  f"buy-side sweep at {latest_sweep.level:.5f}, "
                  f"{structure_break.type} at {structure_break.level:.5f}, "
                  f"bearish FVG [{entry_fvg.bottom:.5f}-{entry_fvg.top:.5f}]")

    signal = TradeSignal(
        direction=direction,
        entry_zone_top=entry_fvg.top,
        entry_zone_bottom=entry_fvg.bottom,
        suggested_sl=suggested_sl,
        bias_confidence=bias.confidence,
        reason=reason,
    )

    logger.info("SIGNAL: %s", reason)
    return signal
