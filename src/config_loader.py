"""Configuration loader for trading bot .cfg files."""

import configparser
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


@dataclass
class SessionConfig:
    london_start: str = "08:00"
    london_end: str = "12:00"
    ny_start: str = "13:00"
    ny_end: str = "17:00"
    timezone: str = "UTC"
    enabled_sessions: List[str] = field(default_factory=lambda: ["london", "new_york"])
    max_spread_points: int = 30


@dataclass
class AssetConfig:
    symbols: List[str] = field(default_factory=lambda: ["US30"])
    htf: str = "M15"
    setup_tf: str = "M3"
    entry_tf: str = "M1"
    session: SessionConfig = field(default_factory=SessionConfig)


@dataclass
class StopLossConfig:
    method: str = "dynamic"
    fixed_sl_points: int = 500


@dataclass
class TakeProfitConfig:
    method: str = "rr_ratio"
    rr_ratio: float = 2.5
    tp1_rr: float = 1.0
    tp2_rr: float = 1.5
    tp3_rr: float = 2.5


@dataclass
class BreakevenConfig:
    enabled: bool = True
    trigger_rr: float = 1.0


@dataclass
class RiskConfig:
    mode: str = "percent"
    risk_percent: float = 0.25
    fixed_lot: float = 0.01
    max_trades_per_day: int = 2
    max_daily_loss_percent: float = 2.0
    stoploss: StopLossConfig = field(default_factory=StopLossConfig)
    takeprofit: TakeProfitConfig = field(default_factory=TakeProfitConfig)
    breakeven: BreakevenConfig = field(default_factory=BreakevenConfig)


@dataclass
class BiasConfig:
    lookback_bars: int = 50
    use_fvg_context: bool = True
    use_premium_discount: bool = True
    min_confidence: float = 0.50


@dataclass
class LiquidityConfig:
    swing_lookback: int = 20
    min_sweep_pips: float = 5.0
    max_age_bars: int = 15


@dataclass
class StructureConfig:
    confirmation: str = "candle_close"
    mss_timeframes: List[str] = field(default_factory=lambda: ["M1", "M3"])
    max_age_bars: int = 8


@dataclass
class FVGConfig:
    min_gap_pips: float = 3.0
    max_age_bars: int = 50
    allow_pre_break_bars: int = 3


@dataclass
class StrategyConfig:
    bias: BiasConfig = field(default_factory=BiasConfig)
    liquidity: LiquidityConfig = field(default_factory=LiquidityConfig)
    structure: StructureConfig = field(default_factory=StructureConfig)
    fvg: FVGConfig = field(default_factory=FVGConfig)


def _parse_bool(value: str) -> bool:
    return value.lower() in ("true", "1", "yes")


def _parse_list(value: str) -> List[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def load_asset_config(path: str) -> AssetConfig:
    cfg = configparser.ConfigParser()
    cfg.read(path)

    session = SessionConfig(
        london_start=cfg.get("session", "london_start", fallback="08:00"),
        london_end=cfg.get("session", "london_end", fallback="12:00"),
        ny_start=cfg.get("session", "ny_start", fallback="13:00"),
        ny_end=cfg.get("session", "ny_end", fallback="17:00"),
        timezone=cfg.get("session", "timezone", fallback="UTC"),
        enabled_sessions=_parse_list(cfg.get("session", "enabled_sessions", fallback="london,new_york")),
        max_spread_points=cfg.getint("spread", "max_spread_points", fallback=30),
    )

    return AssetConfig(
        symbols=_parse_list(cfg.get("symbols", "symbols", fallback="US30")),
        htf=cfg.get("timeframes", "htf", fallback="M15"),
        setup_tf=cfg.get("timeframes", "setup", fallback="M3"),
        entry_tf=cfg.get("timeframes", "entry", fallback="M1"),
        session=session,
    )


def load_risk_config(path: str) -> RiskConfig:
    cfg = configparser.ConfigParser()
    cfg.read(path)

    sl = StopLossConfig(
        method=cfg.get("stoploss", "method", fallback="dynamic"),
        fixed_sl_points=cfg.getint("stoploss", "fixed_sl_points", fallback=500),
    )

    tp = TakeProfitConfig(
        method=cfg.get("takeprofit", "method", fallback="rr_ratio"),
        rr_ratio=cfg.getfloat("takeprofit", "rr_ratio", fallback=2.5),
        tp1_rr=cfg.getfloat("takeprofit", "tp1_rr", fallback=1.0),
        tp2_rr=cfg.getfloat("takeprofit", "tp2_rr", fallback=1.5),
        tp3_rr=cfg.getfloat("takeprofit", "tp3_rr", fallback=2.5),
    )

    be = BreakevenConfig(
        enabled=_parse_bool(cfg.get("breakeven", "enabled", fallback="true")),
        trigger_rr=cfg.getfloat("breakeven", "trigger_rr", fallback=1.0),
    )

    return RiskConfig(
        mode=cfg.get("risk", "mode", fallback="percent"),
        risk_percent=cfg.getfloat("risk", "risk_percent", fallback=0.25),
        fixed_lot=cfg.getfloat("risk", "fixed_lot", fallback=0.01),
        max_trades_per_day=cfg.getint("risk", "max_trades_per_day", fallback=2),
        max_daily_loss_percent=cfg.getfloat("risk", "max_daily_loss_percent", fallback=2.0),
        stoploss=sl,
        takeprofit=tp,
        breakeven=be,
    )


def load_strategy_config(path: str) -> StrategyConfig:
    cfg = configparser.ConfigParser()
    cfg.read(path)

    bias = BiasConfig(
        lookback_bars=cfg.getint("bias", "lookback_bars", fallback=50),
        use_fvg_context=_parse_bool(cfg.get("bias", "use_fvg_context", fallback="true")),
        use_premium_discount=_parse_bool(cfg.get("bias", "use_premium_discount", fallback="true")),
        min_confidence=cfg.getfloat("bias", "min_confidence", fallback=0.50),
    )

    liquidity = LiquidityConfig(
        swing_lookback=cfg.getint("liquidity", "swing_lookback", fallback=20),
        min_sweep_pips=cfg.getfloat("liquidity", "min_sweep_pips", fallback=5.0),
        max_age_bars=cfg.getint("liquidity", "max_age_bars", fallback=15),
    )

    structure = StructureConfig(
        confirmation=cfg.get("structure", "confirmation", fallback="candle_close"),
        mss_timeframes=_parse_list(cfg.get("structure", "mss_timeframes", fallback="M1,M3")),
        max_age_bars=cfg.getint("structure", "max_age_bars", fallback=8),
    )

    fvg = FVGConfig(
        min_gap_pips=cfg.getfloat("fvg", "min_gap_pips", fallback=3.0),
        max_age_bars=cfg.getint("fvg", "max_age_bars", fallback=50),
        allow_pre_break_bars=cfg.getint("fvg", "allow_pre_break_bars", fallback=3),
    )

    return StrategyConfig(bias=bias, liquidity=liquidity, structure=structure, fvg=fvg)


def load_all_configs(config_dir: str) -> tuple:
    """Load all configuration files from a directory.

    Returns:
        (AssetConfig, RiskConfig, StrategyConfig)
    """
    config_path = Path(config_dir)
    asset_cfg = load_asset_config(str(config_path / "assets.cfg"))
    risk_cfg = load_risk_config(str(config_path / "risk.cfg"))
    strategy_cfg = load_strategy_config(str(config_path / "strategy.cfg"))
    return asset_cfg, risk_cfg, strategy_cfg
