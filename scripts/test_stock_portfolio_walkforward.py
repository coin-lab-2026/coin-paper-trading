import unittest
from scripts.stock_portfolio_walkforward import run_portfolio, exit_plan

class PortfolioRiskTests(unittest.TestCase):
    def test_exit_plan_is_bounded(self):
        p=exit_plan({"atr":2,"vol":2,"score":75})
        self.assertGreaterEqual(p[0],3); self.assertLessEqual(p[0],8)
        self.assertGreaterEqual(p[1],4); self.assertLessEqual(p[1],12)
    def test_empty_portfolio_is_safe(self):
        r=run_portfolio([])
        self.assertEqual(r["eligible_symbols"],0)
        self.assertEqual(r["trades"],0)
        self.assertEqual(r["return_pct"],0)
    def test_per_symbol_cap_and_shared_portfolio_controls_are_declared(self):
        import scripts.stock_portfolio_walkforward as m
        self.assertEqual(m.NAME_CAP,10_000_000)
        self.assertEqual(m.MAX_POSITIONS,8)
        self.assertEqual(m.MAX_HOLD,20)
        self.assertEqual(m.STOP_COOLDOWN,5)
        self.assertEqual(m.LOSS_STREAK_LIMIT,4)
        self.assertAlmostEqual(m.MAX_DRAWDOWN,.12)
if __name__=="__main__": unittest.main()
