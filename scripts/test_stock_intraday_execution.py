import unittest
from scripts.stock_intraday_execution import protective_exit, trailing_stop_price

class IntradayExecutionTests(unittest.TestCase):
    def test_stop_first_when_both_levels_touched(self):
        fill,reason=protective_exit({"open":100,"high":110,"low":90},100,5,5,slippage=0)
        self.assertEqual(reason,"stop"); self.assertEqual(fill,95)
    def test_gap_through_stop_fills_at_open(self):
        fill,reason=protective_exit({"open":90,"high":95,"low":88},100,5,10,slippage=0)
        self.assertEqual(reason,"stop_gap"); self.assertEqual(fill,90)
    def test_intraday_stop_fill(self):
        fill,reason=protective_exit({"open":100,"high":103,"low":94},100,5,10,slippage=0)
        self.assertEqual(reason,"stop"); self.assertEqual(fill,95)
    def test_intraday_target_fill(self):
        fill,reason=protective_exit({"open":100,"high":111,"low":99},100,5,10,slippage=0)
        self.assertEqual(reason,"target"); self.assertAlmostEqual(fill,110,places=8)
    def test_gap_above_target_fills_at_open(self):
        fill,reason=protective_exit({"open":112,"high":115,"low":108},100,5,10,slippage=0)
        self.assertEqual(reason,"target_gap"); self.assertEqual(fill,112)
    def test_strategy_qa_uses_20_session_time_exit(self):
        from scripts.stock_strategy_multisymbol_qa import MAX_HOLD
        self.assertEqual(MAX_HOLD,20)

    def test_trailing_stop_uses_prior_peak_only(self):
        # A new high on today's candle must not retroactively create a stop
        # that is then considered hit by the same candle's low.
        self.assertIsNone(trailing_stop_price(100, 105, 6, 3))
        self.assertAlmostEqual(trailing_stop_price(100, 107, 6, 3), 103.79)

    def test_trailing_stop_is_applied(self):
        fill,reason=protective_exit({"open":105,"high":108,"low":103},100,5,20,trail_price=104,slippage=0)
        self.assertEqual(reason,"stop"); self.assertEqual(fill,104)
if __name__=="__main__": unittest.main()
