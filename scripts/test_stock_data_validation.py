import unittest

from scripts.stock_data_validation import normalize_bar


class NormalizeBarTests(unittest.TestCase):
    def test_valid_ohlcv_is_normalized(self):
        row = normalize_bar("2026-12-18", 101, 110, 99, 105, 1234.9)
        self.assertEqual(row, {
            "date": "2026-12-18", "open": 101.0, "high": 110.0,
            "low": 99.0, "close": 105.0, "volume": 1234,
        })

    def test_missing_ohlc_uses_close_as_safe_fallback(self):
        row = normalize_bar("2026-12-18", None, None, None, 105, None)
        self.assertEqual((row["open"], row["high"], row["low"]), (105.0, 105.0, 105.0))
        self.assertIsNone(row["volume"])

    def test_rejects_high_below_close(self):
        self.assertIsNone(normalize_bar("2026-12-18", 101, 104, 99, 105, 100))

    def test_rejects_low_above_close(self):
        self.assertIsNone(normalize_bar("2026-12-18", 106, 110, 106, 105, 100))

    def test_rejects_nonpositive_open(self):
        self.assertIsNone(normalize_bar("2026-12-18", 0, 110, 99, 105, 100))

    def test_rejects_nonpositive_close(self):
        self.assertIsNone(normalize_bar("2026-12-18", 1, 1, 1, 0, 100))

    def test_rejects_non_iso_date(self):
        self.assertIsNone(normalize_bar("2026/12/18", 101, 110, 99, 105, 100))

    def test_invalid_volume_does_not_corrupt_prices(self):
        row = normalize_bar("2026-12-18", 101, 110, 99, 105, -1)
        self.assertIsNotNone(row)
        self.assertIsNone(row["volume"])


if __name__ == "__main__":
    unittest.main()
