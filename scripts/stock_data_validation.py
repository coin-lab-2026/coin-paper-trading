"""Strict, dependency-light validation for daily OHLCV bars."""
from datetime import date
import math


def normalize_bar(day, open_value, high_value, low_value, close_value, volume_value):
    """Return a normalized OHLCV dict, or None when any required price is unsafe."""
    try:
        parsed = date.fromisoformat(str(day))
        if parsed.isoformat() != str(day):
            return None
        prices = [float(value) for value in (open_value, high_value, low_value, close_value)]
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(value) and value > 0 for value in prices):
        return None

    open_price, high, low, close = prices
    if high < max(open_price, close, low) or low > min(open_price, close, high):
        return None

    volume = None
    try:
        candidate = float(volume_value)
        if math.isfinite(candidate) and candidate >= 0:
            volume = int(candidate)
    except (TypeError, ValueError, OverflowError):
        pass

    return {
        "date": parsed.isoformat(),
        "open": round(open_price, 4),
        "high": round(high, 4),
        "low": round(low, 4),
        "close": round(close, 4),
        "volume": volume,
    }
