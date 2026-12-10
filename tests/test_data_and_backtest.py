import tempfile
import time
import unittest
from unittest import mock
import numpy as np
import pandas as pd
import backtest
import mexc_data
from config import CONFIG
from strategy import add_spike_columns, fade_signals

TICKER_PAYLOAD = {"success": True, "code": 0, "data": [
    {"symbol": "BTC_USDT", "volume24": 5_000_000, "amount24": 9.0e9},
    {"symbol": "ETH_USDT", "volume24": 8_000_000, "amount24": 4.0e9},
    {"symbol": "BTC_USD", "volume24": 10, "amount24": 99.0e9},
    {"symbol": "DEAD_USDT", "volume24": 0, "amount24": 0}]}

FUNDING_PAYLOAD = {"success": True, "data": {"resultList": [
    {"symbol": "BTC_USDT", "fundingRate": 0.0003, "settleTime": 2_000_000_000_000},
    {"symbol": "BTC_USDT", "fundingRate": -0.0001, "settleTime": 1_000_000_000_000}]}}

def spike_market(next_bar):
    rows = [{"timestamp": i * 900, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 10} for i in range(40)]
    rows.append({"timestamp": 40 * 900, "open": 100, "high": 100.2, "low": 94, "close": 94.5, "volume": 50})
    rows.append({"timestamp": 41 * 900, **next_bar, "volume": 10})
    rows.append({"timestamp": 42 * 900, "open": 96, "high": 97, "low": 95, "close": 96, "volume": 10})
    return add_spike_columns(pd.DataFrame(rows))

def synthetic_candles(seed, days=400):
    rng = np.random.default_rng(seed)
    n, step = days * 96, CONFIG.candle_seconds
    end = (int(time.time()) // step) * step - 3 * step
    ts = end - np.arange(n - 1, -1, -1) * step
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.003, n)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.002, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.002, n))
    vol = rng.lognormal(5, 0.6, n)
    vol[rng.random(n) < 0.01] *= 8            # volume spikes
    return pd.DataFrame({"timestamp": ts, "open": open_, "high": high, "low": low, "close": close, "volume": vol})

class DataTests(unittest.TestCase):
    def test_top_symbols_real_shape(self):
        with mock.patch.object(mexc_data, "_get_json", return_value=TICKER_PAYLOAD):
            self.assertEqual(mexc_data.get_top_symbols(10), ["BTC_USDT", "ETH_USDT"])

    def test_top_symbols_raises_instead_of_empty(self):
        with mock.patch.object(mexc_data, "_get_json", return_value={"success": True, "data": [{"symbol": "BTC_USDT"}]}):
            with self.assertRaises(RuntimeError):
                mexc_data.get_top_symbols(10)

    def test_funding_history_parsing(self):
        with mock.patch.object(mexc_data, "_get_json", return_value=FUNDING_PAYLOAD), \
             mock.patch.object(mexc_data.time, "sleep"):
            f = mexc_data.fetch_funding_history("BTC_USDT", 1_500_000_000)
        self.assertEqual(list(f.columns), ["timestamp", "funding_rate"])
        self.assertEqual(f.timestamp.tolist(), [1_000_000_000, 2_000_000_000])
        self.assertAlmostEqual(f.funding_rate.iloc[-1], 0.0003)

class SimulationTests(unittest.TestCase):
    def test_take_profit_trade_long_fade(self):
        d = spike_market({"open": 95, "high": 97.5, "low": 94.8, "close": 97})
        sig = fade_signals(d, 2.5, 2.0, False)
        t = backtest.simulate_symbol(d, sig, 2.0, 0, "X")
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["direction"], t[0]["exit_reason"]), ("LONG", "TP"))
        self.assertAlmostEqual(t[0]["stop"], 94.0)
        self.assertAlmostEqual(t[0]["target"], 97.0)
        self.assertTrue(1.8 < t[0]["R_net"] < 1.9)      # 2R minus costs

    def test_stop_assumed_first_when_both_touched(self):
        d = spike_market({"open": 95, "high": 97.5, "low": 93.9, "close": 96})
        t = backtest.simulate_symbol(d, fade_signals(d, 2.5, 2.0, False), 2.0, 0, "X")
        self.assertEqual(t[0]["exit_reason"], "SL")
        self.assertLess(t[0]["R_net"], -1.0)

    def test_gap_below_stop_is_skipped(self):
        d = spike_market({"open": 93, "high": 94, "low": 92, "close": 93})
        self.assertEqual(backtest.simulate_symbol(d, fade_signals(d, 2.5, 2.0, False), 2.0, 0, "X"), [])

class FullRunTests(unittest.TestCase):
    def test_full_run_writes_reports(self):
        data = {s: synthetic_candles(i) for i, s in enumerate(["AAA_USDT", "BBB_USDT"])}
        def fake_klines(symbol, start, end):
            return data[symbol]
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(backtest, "get_top_symbols", return_value=list(data)), \
             mock.patch.object(backtest, "fetch_klines", side_effect=fake_klines), \
             mock.patch.object(backtest, "fetch_funding_history", return_value=pd.DataFrame(
                 {"timestamp": [0], "funding_rate": [0.0]})):
            report = backtest.run(2, tmp)
            self.assertEqual(report["symbols_downloaded"], 2)
            self.assertTrue(any(r["trades"] > 0 for r in report["results"]))
            self.assertIn("verdict", report)

    def test_fails_loudly_when_no_symbols_download(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(backtest, "get_top_symbols", return_value=["AAA_USDT"]), \
             mock.patch.object(backtest, "fetch_klines", side_effect=RuntimeError("boom")):
            with self.assertRaises(SystemExit):
                backtest.run(1, tmp)

if __name__ == "__main__":
    unittest.main()
