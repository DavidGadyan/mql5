"""MetaTrader 5 connector using the official Python package."""

import logging
import time
from dataclasses import dataclass
from typing import List, Optional

import pandas as pd

logger = logging.getLogger(__name__)

try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    mt5 = None
    MT5_AVAILABLE = False

TIMEFRAME_MAP = {
    "M1": mt5.TIMEFRAME_M1 if MT5_AVAILABLE else 1,
    "M3": mt5.TIMEFRAME_M3 if MT5_AVAILABLE else 3,
    "M5": mt5.TIMEFRAME_M5 if MT5_AVAILABLE else 5,
    "M15": mt5.TIMEFRAME_M15 if MT5_AVAILABLE else 15,
    "M30": mt5.TIMEFRAME_M30 if MT5_AVAILABLE else 30,
    "H1": mt5.TIMEFRAME_H1 if MT5_AVAILABLE else 60,
    "H4": mt5.TIMEFRAME_H4 if MT5_AVAILABLE else 240,
    "D1": mt5.TIMEFRAME_D1 if MT5_AVAILABLE else 1440,
}


@dataclass
class AccountInfo:
    balance: float
    equity: float
    margin_free: float
    currency: str


@dataclass
class Position:
    ticket: int
    symbol: str
    type: int  # 0=BUY, 1=SELL
    volume: float
    price_open: float
    sl: float
    tp: float
    profit: float
    time: int


class MT5Connector:
    def __init__(self, timeout: float = 10.0):
        self._timeout = timeout
        self._connected = False

    @property
    def is_demo(self) -> bool:
        return False

    def connect(self, login: Optional[int] = None, password: Optional[str] = None,
                server: Optional[str] = None, retries: int = 1,
                quiet: bool = False) -> bool:
        """Connect to a running MetaTrader 5 terminal."""
        log_fn = logger.info if quiet else logger.error

        if not MT5_AVAILABLE:
            log_fn("MetaTrader5 Python package is not installed in this environment.")
            return False

        for attempt in range(1, retries + 1):
            try:
                if not mt5.initialize():
                    raise RuntimeError(f"initialize failed: {mt5.last_error()}")

                if login and password and server:
                    if not mt5.login(login, password=password, server=server):
                        raise RuntimeError(f"login failed: {mt5.last_error()}")

                self._connected = True
                terminal_info = mt5.terminal_info()
                terminal_name = terminal_info.name if terminal_info else "MetaTrader 5"
                logger.info("Connected to %s via official MetaTrader5 API", terminal_name)

                account = mt5.account_info()
                if account is not None:
                    logger.info("Account: %.2f %s (equity: %.2f)",
                                account.balance, account.currency, account.equity)
                return True
            except RuntimeError as exc:
                attempt_log = logger.info if quiet else logger.warning
                attempt_log("MT5 connection failed (attempt %d/%d): %s", attempt, retries, exc)
                try:
                    mt5.shutdown()
                except RuntimeError:
                    pass
                if attempt < retries:
                    time.sleep(min(self._timeout, 2.0))

        log_fn("Failed to connect to a running MetaTrader 5 terminal.")
        return False

    def disconnect(self):
        if MT5_AVAILABLE:
            try:
                mt5.shutdown()
            except RuntimeError:
                pass
        self._connected = False
        logger.info("Disconnected from MetaTrader 5")

    def get_account_info(self) -> Optional[AccountInfo]:
        if not self._connected or not MT5_AVAILABLE:
            return None

        info = mt5.account_info()
        if info is None:
            logger.error("Failed to get account info: %s", mt5.last_error())
            return None

        return AccountInfo(
            balance=float(info.balance),
            equity=float(info.equity),
            margin_free=float(info.margin_free),
            currency=str(info.currency),
        )

    def get_bars(self, symbol: str, timeframe: str, count: int) -> Optional[pd.DataFrame]:
        if not self._connected or not MT5_AVAILABLE:
            return None

        tf = TIMEFRAME_MAP.get(timeframe)
        if tf is None:
            logger.error("Unsupported timeframe: %s", timeframe)
            return None

        rates = mt5.copy_rates_from_pos(symbol, tf, 0, count)
        if rates is None or len(rates) == 0:
            logger.error("Failed to get bars for %s %s: %s", symbol, timeframe, mt5.last_error())
            return None

        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        df.rename(columns={"time": "datetime", "tick_volume": "volume"}, inplace=True)
        return df[["datetime", "open", "high", "low", "close", "volume"]]

    def get_symbol_info(self, symbol: str):
        if not self._connected or not MT5_AVAILABLE:
            return None

        info = mt5.symbol_info(symbol)
        if info is None:
            logger.error("Symbol %s not found: %s", symbol, mt5.last_error())
            return None
        return info

    def get_current_price(self, symbol: str) -> Optional[tuple]:
        if not self._connected or not MT5_AVAILABLE:
            return None

        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            logger.error("Failed to get tick for %s: %s", symbol, mt5.last_error())
            return None
        return float(tick.bid), float(tick.ask)

    def get_spread(self, symbol: str) -> Optional[int]:
        info = self.get_symbol_info(symbol)
        if info is None:
            return None
        return int(info.spread)

    def open_order(self, symbol: str, order_type: str, lot: float,
                   sl: float = 0.0, tp: float = 0.0,
                   comment: str = "ICT_BOT") -> Optional[int]:
        if not self._connected or not MT5_AVAILABLE:
            return None

        symbol_info = mt5.symbol_info(symbol)
        tick = mt5.symbol_info_tick(symbol)
        if symbol_info is None or tick is None:
            logger.error("Failed to prepare order for %s", symbol)
            return None

        if not symbol_info.visible:
            mt5.symbol_select(symbol, True)

        if order_type.upper() == "BUY":
            trade_type = mt5.ORDER_TYPE_BUY
            price = tick.ask
        elif order_type.upper() == "SELL":
            trade_type = mt5.ORDER_TYPE_SELL
            price = tick.bid
        else:
            logger.error("Invalid order type: %s", order_type)
            return None

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": lot,
            "type": trade_type,
            "price": price,
            "sl": round(sl, symbol_info.digits),
            "tp": round(tp, symbol_info.digits),
            "deviation": 20,
            "magic": 123456,
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error("Order failed for %s: %s", symbol, result.retcode if result else mt5.last_error())
            return None

        logger.info("Order opened: %s %s %.2f lots @ %.5f | SL=%.5f TP=%.5f | ticket=%d",
                    order_type, symbol, lot, price, sl, tp, result.order)
        return int(result.order)

    def modify_order(self, ticket: int, sl: float = None, tp: float = None) -> bool:
        if not self._connected or not MT5_AVAILABLE:
            return False

        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            logger.error("Position %d not found", ticket)
            return False

        pos = positions[0]
        symbol_info = mt5.symbol_info(pos.symbol)
        digits = symbol_info.digits if symbol_info else 5
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "symbol": pos.symbol,
            "sl": round(sl, digits) if sl is not None else pos.sl,
            "tp": round(tp, digits) if tp is not None else pos.tp,
        }

        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error("Modify failed for ticket %d: %s", ticket, result.retcode if result else mt5.last_error())
            return False

        logger.info("Modified ticket %d: SL=%.5f TP=%.5f", ticket, request["sl"], request["tp"])
        return True

    def close_order(self, ticket: int) -> bool:
        if not self._connected or not MT5_AVAILABLE:
            return False

        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            logger.error("Position %d not found", ticket)
            return False

        pos = positions[0]
        tick = mt5.symbol_info_tick(pos.symbol)
        if tick is None:
            return False

        close_type = mt5.ORDER_TYPE_SELL if pos.type == 0 else mt5.ORDER_TYPE_BUY
        price = tick.bid if pos.type == 0 else tick.ask
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": pos.symbol,
            "volume": pos.volume,
            "type": close_type,
            "position": ticket,
            "price": price,
            "deviation": 20,
            "magic": 123456,
            "comment": "ICT_BOT_CLOSE",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }

        result = mt5.order_send(request)
        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error("Close failed for ticket %d: %s", ticket, result.retcode if result else mt5.last_error())
            return False

        logger.info("Closed ticket %d", ticket)
        return True

    def get_open_positions(self, symbol: Optional[str] = None,
                           magic: int = 123456) -> List[Position]:
        if not self._connected or not MT5_AVAILABLE:
            return []

        positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
        if positions is None:
            return []

        result = []
        for pos in positions:
            if getattr(pos, "magic", None) != magic:
                continue
            result.append(Position(
                ticket=int(pos.ticket),
                symbol=str(pos.symbol),
                type=int(pos.type),
                volume=float(pos.volume),
                price_open=float(pos.price_open),
                sl=float(pos.sl),
                tp=float(pos.tp),
                profit=float(pos.profit),
                time=int(pos.time),
            ))
        return result
