"""Strict, dependency-light validation for daily OHLCV bars."""
from datetime import date
import math


def normalize_bar(day, open_value, high_value, low_value, close_value, volume_value):
    """Return a normalized OHLCV dict, or None when the candle is unsafe."""
    try:
        parsed = date.fromisoformat(str(day))
        if parsed.isoformat() != str(day):
            return None
        close = float(close_value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(close) or close <= 0:
        return None

    def price_or_close(value):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return close
        if not math.isfinite(number):
            return close
        return number if number > 0 else None

    open_price = price_or_close(open_value)
    high = price_or_close(high_value)
    low = price_or_close(low_value)
    if any(value is None for value in (open_price, high, low)):
        return None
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
