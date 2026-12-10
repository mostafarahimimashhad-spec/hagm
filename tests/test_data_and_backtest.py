import tempfile
import time
import unittest
from unittest import mock

import numpy as np
import pandas as pd

import backtest
import mexc_data
from config import CONFIG

# Shape of the real MEXC Futures ticker response: 24h turnover is "amount24",
# 24h volume is "volume24" (there are NO plain "amount"/"volume" keys).
TICKER_PAYLOAD = {
    "success": True,
    "code": 0,
    "data": [
        {"symbol": "BTC_USDT", "lastPrice": 90000, "volume24": 5_000_000, "amount24": 9.0e9},
        {"symbol": "ETH_USDT", "lastPrice": 3000, "volume24": 8_000_000, "amount24": 4.0e9},
        {"symbol": "DOGE_USDT", "lastPrice": 0.3, "volume24": 1_000_000, "amount24": 5.0e8},
        {"symbol": "BTC_USD", "lastPrice": 90000, "volume24": 10, "amount24": 99.0e9},  # not USDT
        {"symbol": "DEAD_USDT", "lastPrice": 1, "volume24": 0, "amount24": 0},          # no turnover
    ],
}


def synthetic_candles(seed, days=400):
    """Random-walk 15m candles ending a few candles ago, with volume spikes."""
    rng = np.random.default_rng(seed)
    n = days * 96
    step = CONFIG.candle_seconds
    end = (int(time.time()) // step) * step - 3 * step
    ts = end - np.arange(n - 1, -1, -1) * step
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.003, n)))
    open_ = np.concatenate([[close[0]], close[:-1]])
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.002, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.002, n))
    vol = rng.lognormal(5, 0.6, n)
    return pd.DataFrame({"timestamp": ts, "open": open_, "high": high,
                         "low": low, "close": close, "volume": vol})


class TopSymbolsTests(unittest.TestCase):
    def test_parses_real_ticker_shape(self):
        with mock.patch.object(mexc_data, "_get_json", return_value=TICKER_PAYLOAD):
            symbols = mexc_data.get_top_symbols(10)
        self.assertEqual(symbols, ["BTC_USDT", "ETH_USDT", "DOGE_USDT"])

    def test_limit_is_respected(self):
        with mock.patch.object(mexc_data, "_get_json", return_value=TICKER_PAYLOAD):
            self.assertEqual(mexc_data.get_top_symbols(2), ["BTC_USDT", "ETH_USDT"])

    def test_raises_instead_of_returning_empty_list(self):
        bad = {"success": True, "data": [{"symbol": "BTC_USDT", "foo": 1}]}
        with mock.patch.object(mexc_data, "_get_json", return_value=bad):
            with self.assertRaises(RuntimeError):
                mexc_data.get_top_symbols(10)


class SimulateTests(unittest.TestCase):
    def test_simulate_symbol_produces_trades_on_synthetic_data(self):
        df = synthetic_candles(1, days=120)
        trades = backtest.simulate_symbol(df, "X_USDT", 1.0, int(df.timestamp.iloc[0]), int(df.timestamp.iloc[-1]))
        self.assertGreater(len(trades), 50)
        self.assertTrue({"LONG", "SHORT"} <= {t["direction"] for t in trades})
        for t in trades:
            self.assertIn(t["exit_reason"], {"SL", "TP", "TIME"})

    def test_higher_threshold_means_fewer_trades(self):
        df = synthetic_candles(2, days=120)
        a, b = int(df.timestamp.iloc[0]), int(df.timestamp.iloc[-1])
        n1 = len(backtest.simulate_symbol(df, "X", 1.0, a, b))
        n2 = len(backtest.simulate_symbol(df, "X", 2.0, a, b))
        self.assertGreater(n1, n2)
        self.assertGreater(n2, 0)


class EndToEndBacktestTests(unittest.TestCase):
    def test_full_run_writes_non_empty_reports(self):
        data = {"A_USDT": synthetic_candles(3), "B_USDT": synthetic_candles(4)}
        with tempfile.TemporaryDirectory() as out, \
             mock.patch.object(backtest, "get_top_symbols", return_value=list(data)), \
             mock.patch.object(backtest, "fetch_klines", side_effect=lambda s, a, b: data[s]):
            report = backtest.run(2, out)
            self.assertEqual(report["symbols_downloaded"], 2)
            year = [r for r in report["results"] if r["period"] == "365d"]
            self.assertTrue(all(r["trades"] > 0 for r in year))
            trades = pd.read_csv(f"{out}/trades_365d_vol1.csv")
            self.assertGreater(len(trades), 100)

    def test_run_fails_loudly_when_no_symbols_found(self):
        with tempfile.TemporaryDirectory() as out, \
             mock.patch.object(backtest, "get_top_symbols", return_value=[]):
            with self.assertRaises(SystemExit):
                backtest.run(40, out)

    def test_run_fails_loudly_when_every_download_fails(self):
        with tempfile.TemporaryDirectory() as out, \
             mock.patch.object(backtest, "get_top_symbols", return_value=["A_USDT", "B_USDT"]), \
             mock.patch.object(backtest, "fetch_klines", side_effect=RuntimeError("403 geo-blocked")):
            with self.assertRaises(SystemExit):
                backtest.run(2, out)


if __name__ == "__main__":
    unittest.main()
