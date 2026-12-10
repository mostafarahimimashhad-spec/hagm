import unittest
import pandas as pd
from strategy import add_breakout_columns

class StrategyTests(unittest.TestCase):
    def test_previous_candles_only_and_volume_spike(self):
        rows=[{"timestamp":i*900,"open":100,"high":101,"low":99,"close":100,"volume":10} for i in range(25)]
        rows.append({"timestamp":25*900,"open":100,"high":105,"low":100,"close":104,"volume":20})
        last=add_breakout_columns(pd.DataFrame(rows)).iloc[-1]
        self.assertEqual(last.resistance,101); self.assertEqual(last.avg_volume,10)
        self.assertEqual(last.volume_ratio,2); self.assertTrue(last.long_signal)

    def test_no_signal_when_close_does_not_break_level(self):
        rows=[{"timestamp":i*900,"open":100,"high":101,"low":99,"close":100,"volume":10} for i in range(25)]
        rows.append({"timestamp":25*900,"open":100,"high":103,"low":99,"close":100.5,"volume":30})
        last=add_breakout_columns(pd.DataFrame(rows)).iloc[-1]
        self.assertFalse(bool(last.long_signal))

if __name__=="__main__": unittest.main()
