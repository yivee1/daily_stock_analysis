import unittest
from datetime import date,timedelta

from strategy_lab.engine import simulate, paired_interval


class StrategyLabTest(unittest.TestCase):
    def setUp(self):
        self.dates = [(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(65)]
        self.bars = [(100+i,102+i,98+i,101+i) for i in range(65)]

    def test_buy_hold_size_sell_cost_and_same_window(self):
        result = simulate(self.dates,self.bars,{"kind":"buy_hold","params":{}},60,62,1000,10)
        first,last = result["fills"]
        self.assertEqual(first["reference_price"],160)
        self.assertEqual(first["decision_date"],self.dates[59])
        self.assertEqual(last["clock"],"scheduled_final_close")
        self.assertAlmostEqual(result["metrics"]["net_return"],162*.999/(160*1.001)-1)
        self.assertEqual(result["metrics"]["round_trips"],1)

    def test_future_price_cannot_modify_prior_open_fill(self):
        rule = {"kind":"sma","params":{"window":20}}
        before = simulate(self.dates,self.bars,rule,60,65,1000,10)
        revised = list(self.bars)
        revised[60] = (160,170,9,10)
        after = simulate(self.dates,revised,rule,60,65,1000,10)
        self.assertEqual(before["fills"][0],after["fills"][0])
        self.assertEqual(after["fills"][1]["decision_date"],self.dates[60])
        self.assertEqual(after["fills"][1]["date"],self.dates[61])

    def test_bootstrap_is_reproducible_and_paired(self):
        self.assertEqual(paired_interval([0.01]*60),[0.01,0.01])
        self.assertIsNone(paired_interval([0.01]*3))
