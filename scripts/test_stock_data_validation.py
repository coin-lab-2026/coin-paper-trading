import unittest

from scripts.stock_data_validation import normalize_bar


class NormalizeBarTests(unittest.TestCase):
    def test_valid_ohlcv_is_normalized(self):
        row = normalize_bar("2026-12-18", 101, 110, 99, 105, 1234.9)
        self.assertEqual(row, {
            "date": "2026-12-18", "open": 101.0, "high": 110.0,
            "low": 99.0, "close": 105.0, "volume": 1234,
        })

    def test_missing_ohlc_is_rejected_instead_of_fabricated(self):
        for values in (
            (None, 110, 99, 105, 100),
            (101, None, 99, 105, 100),
            (101, 110, None, 105, 100),
            (101, 110, 99, None, 100),
        ):
            self.assertIsNone(normalize_bar("2026-12-18", *values))

    def test_rejects_non_finite_ohlc(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            self.assertIsNone(normalize_bar("2026-12-18", bad, 110, 99, 105, 100))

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

    def test_rejects_open_above_high_and_low_above_high(self):
        self.assertIsNone(normalize_bar("2026-12-18", 111, 110, 99, 105, 100))
        self.assertIsNone(normalize_bar("2026-12-18", 101, 110, 112, 105, 100))

    def test_invalid_volume_does_not_corrupt_prices(self):
        row = normalize_bar("2026-12-18", 101, 110, 99, 105, -1)
        self.assertIsNotNone(row)
        self.assertIsNone(row["volume"])


if __name__ == "__main__":
    unittest.main()
