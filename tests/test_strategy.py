import unittest
import pandas as pd
from strategy import add_spike_columns, fade_signals

def flat(n=40):
    return [{"timestamp": i * 900, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 10} for i in range(n)]

def frame(extra):
    return add_spike_columns(pd.DataFrame(flat() + extra))

DOWN_SPIKE = {"timestamp": 40 * 900, "open": 100, "high": 100.2, "low": 94, "close": 94.5, "volume": 50}
UP_SPIKE = {"timestamp": 40 * 900, "open": 100, "high": 106, "low": 99.8, "close": 105.5, "volume": 50}

class StrategyTests(unittest.TestCase):
    def test_down_spike_gives_long_fade(self):
        d = frame([DOWN_SPIKE])
        self.assertEqual(fade_signals(d, 2.5, 2.0, False).iloc[-1], 1)

    def test_up_spike_gives_short_fade(self):
        d = frame([UP_SPIKE])
        self.assertEqual(fade_signals(d, 2.5, 2.0, False).iloc[-1], -1)

    def test_no_signal_on_normal_candle(self):
        d = frame(flat(1))
        self.assertEqual(fade_signals(d, 2.5, 2.0, False).iloc[-1], 0)

    def test_no_signal_when_volume_is_low(self):
        d = frame([{**DOWN_SPIKE, "volume": 11}])
        self.assertEqual(fade_signals(d, 2.5, 2.0, False).iloc[-1], 0)

    def test_funding_filter_requires_crowded_side(self):
        funding = pd.DataFrame({"timestamp": [0], "funding_rate": [0.0005]})
        d = add_spike_columns(pd.DataFrame(flat() + [UP_SPIKE]), funding)
        self.assertEqual(fade_signals(d, 2.5, 2.0, True).iloc[-1], -1)   # longs crowded + up spike -> short ok
        d2 = add_spike_columns(pd.DataFrame(flat() + [DOWN_SPIKE]), funding)
        self.assertEqual(fade_signals(d2, 2.5, 2.0, True).iloc[-1], 0)   # positive funding does not support long fade

    def test_funding_filter_without_data_gives_no_signal(self):
        d = frame([UP_SPIKE])
        self.assertEqual(fade_signals(d, 2.5, 2.0, True).iloc[-1], 0)

    def test_reference_values_use_prior_candles_only(self):
        d = frame([DOWN_SPIKE])
        self.assertAlmostEqual(d.iloc[-1].atr, 2.0)
        self.assertAlmostEqual(d.iloc[-1].avg_volume, 10.0)

if __name__ == "__main__":
    unittest.main()
