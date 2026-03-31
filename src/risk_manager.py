"""Risk management: lot sizing, SL/TP calculation, trade limits, breakeven."""

import logging
from dataclasses import dataclass
from datetime import datetime, date
from typing import Optional, List

from src.config_loader import RiskConfig

logger = logging.getLogger(__name__)


@dataclass
class TradeParams:
    lot_size: float
    stop_loss: float
    take_profit: float
    risk_amount: float


class RiskManager:
    def __init__(self, config: RiskConfig):
        self.config = config
        self._trades_today: List[dict] = []
        self._daily_pnl: float = 0.0
        self._current_date: date = date.today()

    def _reset_daily_if_needed(self):
        today = date.today()
        if today != self._current_date:
            self._trades_today.clear()
            self._daily_pnl = 0.0
            self._current_date = today

    def record_trade(self, entry_price: float, direction: str):
        self._reset_daily_if_needed()
        self._trades_today.append({
            "time": datetime.now(),
            "price": entry_price,
            "direction": direction,
        })

    def update_daily_pnl(self, pnl: float):
        self._daily_pnl += pnl

    def can_trade(self, account_balance: float) -> tuple:
        """Check if a new trade is allowed.

        Returns:
            (allowed: bool, reason: str)
        """
        self._reset_daily_if_needed()

        if len(self._trades_today) >= self.config.max_trades_per_day:
            return False, f"Max trades per day reached ({self.config.max_trades_per_day})"

        max_loss = account_balance * (self.config.max_daily_loss_percent / 100)
        if self._daily_pnl <= -max_loss:
            return False, f"Max daily loss reached (${abs(self._daily_pnl):.2f} / ${max_loss:.2f})"

        return True, "OK"

    def calculate_lot_size(self, account_balance: float, sl_distance_points: float,
                           symbol_info) -> float:
        """Calculate lot size based on risk configuration.

        Args:
            account_balance: Account balance in account currency
            sl_distance_points: Distance to stop loss in points
            symbol_info: MT5 symbol info object (needs trade_contract_size, point)

        Returns:
            Lot size rounded to 2 decimal places
        """
        if self.config.mode == "fixed":
            return self.config.fixed_lot

        # Risk percent mode
        risk_amount = account_balance * (self.config.risk_percent / 100)

        if sl_distance_points <= 0:
            logger.warning("Invalid SL distance: %.1f, using fixed lot", sl_distance_points)
            return self.config.fixed_lot

        # lot_size = risk_amount / (sl_points * point_value_per_lot)
        contract_size = getattr(symbol_info, "trade_contract_size", 1.0)
        point = getattr(symbol_info, "point", 0.00001)
        tick_value = getattr(symbol_info, "trade_tick_value", 1.0)
        tick_size = getattr(symbol_info, "trade_tick_size", point)

        value_per_point = (tick_value / tick_size) * point if tick_size > 0 else 1.0
        lot_size = risk_amount / (sl_distance_points * value_per_point)

        # Clamp to symbol limits
        min_lot = getattr(symbol_info, "volume_min", 0.01)
        max_lot = getattr(symbol_info, "volume_max", 100.0)
        step = getattr(symbol_info, "volume_step", 0.01)

        lot_size = max(min_lot, min(max_lot, lot_size))
        # Round to step
        if step > 0:
            lot_size = round(lot_size / step) * step

        lot_size = round(lot_size, 2)
        logger.info("Lot size calculated: %.2f (risk $%.2f, SL %.1f pts)",
                     lot_size, risk_amount, sl_distance_points)
        return lot_size

    def calculate_trade_params(self, entry_price: float, sl_price: float,
                               direction: str, account_balance: float,
                               symbol_info) -> TradeParams:
        """Calculate full trade parameters including lot size and TP.

        Args:
            entry_price: Planned entry price
            sl_price: Stop loss price
            direction: "BUY" or "SELL"
            account_balance: Account balance
            symbol_info: MT5 symbol info

        Returns:
            TradeParams with lot, SL, TP, risk amount
        """
        point = getattr(symbol_info, "point", 0.00001)
        sl_distance = abs(entry_price - sl_price) / point

        lot_size = self.calculate_lot_size(account_balance, sl_distance, symbol_info)

        # Calculate TP based on R:R ratio
        sl_distance_price = abs(entry_price - sl_price)
        tp_distance = sl_distance_price * self.config.takeprofit.rr_ratio

        if direction == "BUY":
            tp_price = entry_price + tp_distance
        else:
            tp_price = entry_price - tp_distance

        risk_amount = account_balance * (self.config.risk_percent / 100)

        return TradeParams(
            lot_size=lot_size,
            stop_loss=sl_price,
            take_profit=tp_price,
            risk_amount=risk_amount,
        )

    def should_move_to_breakeven(self, entry_price: float, current_price: float,
                                 sl_price: float, direction: str) -> bool:
        """Check if position should be moved to breakeven."""
        if not self.config.breakeven.enabled:
            return False

        sl_distance = abs(entry_price - sl_price)
        trigger_distance = sl_distance * self.config.breakeven.trigger_rr

        if direction == "BUY":
            return current_price >= entry_price + trigger_distance
        else:
            return current_price <= entry_price - trigger_distance

    @property
    def trades_today(self) -> int:
        self._reset_daily_if_needed()
        return len(self._trades_today)

    @property
    def daily_pnl(self) -> float:
        self._reset_daily_if_needed()
        return self._daily_pnl
