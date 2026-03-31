"""Main entry point for the ICT/SMC MT5 Trading Bot.

Usage:
    Live mode:  python -m src.main --config config/
    Backtest:   python -m src.main --config config/ --backtest --symbol US30 --days 30
"""

import argparse
import logging
import time
import sys
from pathlib import Path

from src.config_loader import load_all_configs
from src.mt5_connector import MT5Connector
from src.strategy.signal import generate_signal
from src.risk_manager import RiskManager
from src.session_filter import SessionFilter
from src.backtest import run_backtest

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Pip sizes per instrument family
PIP_SIZES = {
    "US30": 1.0,
    "XAUUSD": 0.1,
    "EURUSD": 0.0001,
    "GBPUSD": 0.0001,
    "USDJPY": 0.01,
}


def get_pip_size(symbol: str) -> float:
    for key, val in PIP_SIZES.items():
        if key in symbol.upper():
            return val
    return 0.0001  # default forex


def load_credentials(creds_path: str) -> dict:
    """Parse MT5 credentials file. Expected format: 'Key : Value' per line."""
    creds = {}
    with open(creds_path, "r") as f:
        for line in f:
            line = line.strip()
            if ":" in line and line:
                key, value = line.split(":", 1)
                key = key.strip().lower()
                value = value.strip()
                if key == "login":
                    creds["login"] = int(value)
                elif key == "password":
                    creds["password"] = value
                elif key == "server":
                    creds["server"] = value
    return creds


def run_live(config_dir: str, poll_seconds: int = 10, creds_path: str = None):
    """Run the bot in live mode connected to MT5."""
    asset_cfg, risk_cfg, strategy_cfg = load_all_configs(config_dir)

    creds = {}
    if creds_path:
        creds = load_credentials(creds_path)
        logger.info("Loaded credentials: login=%s server=%s", creds.get("login"), creds.get("server"))

    connector = MT5Connector()
    if not connector.connect(login=creds.get("login"), password=creds.get("password"),
                             server=creds.get("server")):
        logger.error("Failed to connect to MT5. Exiting.")
        sys.exit(1)

    risk_mgr = RiskManager(risk_cfg)
    session_filter = SessionFilter(asset_cfg.session)

    logger.info("Bot started - Symbols: %s | Risk: %s %.2f%% | Max trades/day: %d",
                asset_cfg.symbols, risk_cfg.mode, risk_cfg.risk_percent,
                risk_cfg.max_trades_per_day)

    try:
        while True:
            for symbol in asset_cfg.symbols:
                _process_symbol(
                    symbol, connector, risk_mgr, session_filter,
                    asset_cfg, risk_cfg, strategy_cfg,
                )
            time.sleep(poll_seconds)
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    finally:
        connector.disconnect()


def _process_symbol(symbol: str, connector: MT5Connector, risk_mgr: RiskManager,
                    session_filter: SessionFilter, asset_cfg, risk_cfg, strategy_cfg):
    """Process one symbol: check conditions, manage positions, generate signals."""
    pip_size = get_pip_size(symbol)

    # Check session and spread
    spread = connector.get_spread(symbol)
    session_ok, session_reason = session_filter.can_trade(current_spread=spread)
    if not session_ok:
        logger.debug("[%s] Skipping: %s", symbol, session_reason)
        return

    # Check risk limits
    account = connector.get_account_info()
    if account is None:
        return

    can_trade, risk_reason = risk_mgr.can_trade(account.balance)
    if not can_trade:
        logger.debug("[%s] Skipping: %s", symbol, risk_reason)
        # Still manage existing positions
        _manage_positions(symbol, connector, risk_mgr, risk_cfg, pip_size)
        return

    # Manage existing positions (breakeven, etc.)
    _manage_positions(symbol, connector, risk_mgr, risk_cfg, pip_size)

    # Check if we already have a position on this symbol
    positions = connector.get_open_positions(symbol)
    if positions:
        logger.debug("[%s] Already have %d open position(s)", symbol, len(positions))
        return

    # Fetch data for all timeframes
    bar_counts = {asset_cfg.htf: 100, asset_cfg.setup_tf: 100, asset_cfg.entry_tf: 100}
    dataframes = {}
    for tf, count in bar_counts.items():
        df = connector.get_bars(symbol, tf, count)
        if df is None:
            logger.warning("[%s] Failed to fetch %s data", symbol, tf)
            return
        dataframes[tf] = df

    htf_df = dataframes[asset_cfg.htf]
    setup_df = dataframes[asset_cfg.setup_tf]
    entry_df = dataframes[asset_cfg.entry_tf]

    # Generate signal
    signal = generate_signal(htf_df, setup_df, entry_df, strategy_cfg, pip_size=pip_size)
    if signal is None:
        return

    # Calculate trade parameters
    prices = connector.get_current_price(symbol)
    if prices is None:
        return
    bid, ask = prices

    entry_price = ask if signal.direction == "BUY" else bid
    symbol_info = connector.get_symbol_info(symbol)
    if symbol_info is None:
        return

    params = risk_mgr.calculate_trade_params(
        entry_price, signal.suggested_sl, signal.direction,
        account.balance, symbol_info,
    )

    logger.info("[%s] EXECUTING: %s %.2f lots | Entry=%.5f SL=%.5f TP=%.5f | %s",
                symbol, signal.direction, params.lot_size, entry_price,
                params.stop_loss, params.take_profit, signal.reason)

    ticket = connector.open_order(
        symbol, signal.direction, params.lot_size,
        sl=params.stop_loss, tp=params.take_profit,
    )

    if ticket:
        risk_mgr.record_trade(entry_price, signal.direction)
        logger.info("[%s] Order filled: ticket=%d", symbol, ticket)
    else:
        logger.error("[%s] Order failed", symbol)


def _manage_positions(symbol: str, connector: MT5Connector,
                      risk_mgr: RiskManager, risk_cfg, pip_size: float):
    """Manage open positions: breakeven moves."""
    positions = connector.get_open_positions(symbol)

    for pos in positions:
        direction = "BUY" if pos.type == 0 else "SELL"
        prices = connector.get_current_price(pos.symbol)
        if prices is None:
            continue
        bid, ask = prices
        current_price = bid if direction == "BUY" else ask

        # Check breakeven
        if risk_mgr.should_move_to_breakeven(pos.price_open, current_price,
                                              pos.sl, direction):
            if abs(pos.sl - pos.price_open) > pip_size:  # Not already at BE
                logger.info("[%s] Moving ticket %d to breakeven (entry=%.5f)",
                            symbol, pos.ticket, pos.price_open)
                connector.modify_order(pos.ticket, sl=pos.price_open)


def main():
    parser = argparse.ArgumentParser(description="ICT/SMC MT5 Trading Bot")
    parser.add_argument("--config", type=str, default="config/",
                        help="Path to config directory")
    parser.add_argument("--backtest", action="store_true",
                        help="Run in backtest mode")
    parser.add_argument("--symbol", type=str, default=None,
                        help="Symbol for backtest (overrides config)")
    parser.add_argument("--days", type=int, default=30,
                        help="Number of days for backtest")
    parser.add_argument("--poll", type=int, default=10,
                        help="Polling interval in seconds (live mode)")
    parser.add_argument("--creds", type=str, default=None,
                        help="Path to MT5 credentials file")

    args = parser.parse_args()

    if args.backtest:
        asset_cfg, risk_cfg, strategy_cfg = load_all_configs(args.config)
        symbol = args.symbol or asset_cfg.symbols[0]
        pip_size = get_pip_size(symbol)
        run_backtest(symbol, args.days, asset_cfg, risk_cfg, strategy_cfg, pip_size)
    else:
        run_live(args.config, poll_seconds=args.poll, creds_path=args.creds)


if __name__ == "__main__":
    main()
