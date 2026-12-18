import unittest

from scripts.stock_portfolio_risk import size_position, entry_block_reason


class PositionSizingTests(unittest.TestCase):
    def test_position_is_capped_by_risk_budget(self):
        result = size_position(10_000_000, 10_000_000, 100_000, 5,
                               max_name_exposure=10_000_000)
        self.assertGreater(result["shares"], 0)
        self.assertLessEqual(result["estimated_stop_loss"], 100_000)
        self.assertEqual(result["reason"], "sized")

    def test_name_exposure_cap_is_hard_limit(self):
        result = size_position(10_000_000, 10_000_000, 100_000, 5,
                               current_name_exposure=9_500_000,
                               max_name_exposure=10_000_000)
        self.assertLessEqual(result["name_exposure"], 500_000)

    def test_cash_limit_is_respected(self):
        result = size_position(10_000_000, 50_000, 100_000, 5)
        self.assertEqual(result["shares"], 0)
        self.assertEqual(result["reason"], "cash_limit")

    def test_zero_remaining_name_cap_blocks_entry(self):
        result = size_position(10_000_000, 10_000_000, 100_000, 5,
                               current_name_exposure=10_000_000)
        self.assertEqual(result["shares"], 0)
        self.assertEqual(result["reason"], "name_cap")

    def test_invalid_prices_are_rejected(self):
        self.assertEqual(size_position(1, 1, float("nan"), 5)["reason"],
                         "invalid_input")


class PortfolioGuardTests(unittest.TestCase):
    def test_drawdown_guard(self):
        self.assertEqual(entry_block_reason(8_900_000, 10_000_000, 9_500_000),
                         "max_drawdown")

    def test_daily_loss_guard(self):
        self.assertEqual(entry_block_reason(9_600_000, 10_000_000, 10_000_000),
                         "daily_loss_limit")

    def test_no_guard_when_within_limits(self):
        self.assertIsNone(entry_block_reason(9_800_000, 10_000_000, 9_900_000))


if __name__ == "__main__":
    unittest.main()
