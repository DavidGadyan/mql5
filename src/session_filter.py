"""Session and spread filtering for trade execution windows."""

import logging
from datetime import datetime, time
from typing import Optional

from src.config_loader import SessionConfig

logger = logging.getLogger(__name__)


def parse_time(time_str: str) -> time:
    """Parse HH:MM string to time object."""
    parts = time_str.strip().split(":")
    return time(int(parts[0]), int(parts[1]))


class SessionFilter:
    def __init__(self, config: SessionConfig):
        self.config = config
        self.sessions = {}

        if "london" in config.enabled_sessions:
            self.sessions["london"] = (
                parse_time(config.london_start),
                parse_time(config.london_end),
            )
        if "new_york" in config.enabled_sessions:
            self.sessions["new_york"] = (
                parse_time(config.ny_start),
                parse_time(config.ny_end),
            )

    def is_in_session(self, current_time: Optional[datetime] = None) -> tuple:
        """Check if current time is within any enabled trading session.

        Args:
            current_time: Time to check (defaults to now UTC)

        Returns:
            (in_session: bool, session_name: str or None)
        """
        if current_time is None:
            current_time = datetime.utcnow()

        t = current_time.time() if isinstance(current_time, datetime) else current_time

        for name, (start, end) in self.sessions.items():
            if start <= end:
                if start <= t <= end:
                    return True, name
            else:
                # Handles overnight sessions
                if t >= start or t <= end:
                    return True, name

        return False, None

    def check_spread(self, current_spread: int) -> bool:
        """Check if current spread is within acceptable limits.

        Args:
            current_spread: Current spread in points

        Returns:
            True if spread is acceptable
        """
        if current_spread <= self.config.max_spread_points:
            return True

        logger.warning("Spread too high: %d > %d", current_spread, self.config.max_spread_points)
        return False

    def can_trade(self, current_time: Optional[datetime] = None,
                  current_spread: Optional[int] = None) -> tuple:
        """Combined check for session and spread.

        Returns:
            (allowed: bool, reason: str)
        """
        in_session, session_name = self.is_in_session(current_time)
        if not in_session:
            return False, "Outside trading session"

        if current_spread is not None and not self.check_spread(current_spread):
            return False, f"Spread too high ({current_spread} > {self.config.max_spread_points})"

        return True, f"In {session_name} session"
