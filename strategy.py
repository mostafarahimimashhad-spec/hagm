import numpy as np
import pandas as pd
from config import CONFIG

def add_spike_columns(df, funding=None):
    """Spike = huge range on huge volume (proxy for a liquidation cascade).
    Every reference value uses only PRIOR completed candles; funding is the last settled rate."""
    out = df.copy().reset_index(drop=True)
    prev_close = out["close"].shift(1)
    tr = np.maximum(out["high"] - out["low"],
                    np.maximum((out["high"] - prev_close).abs(), (out["low"] - prev_close).abs()))
    out["atr"] = tr.shift(1).rolling(CONFIG.atr_period).mean()
    out["avg_volume"] = out["volume"].shift(1).rolling(CONFIG.volume_lookback).mean()
    out["volume_ratio"] = out["volume"] / out["avg_volume"].replace(0, np.nan)
    out["range_atr"] = (out["high"] - out["low"]) / out["atr"].replace(0, np.nan)
    out["spike_up"] = out["close"] > out["open"]
    out["funding"] = np.nan
    if funding is not None and len(funding):
        f = funding.sort_values("timestamp")[["timestamp", "funding_rate"]]
        merged = pd.merge_asof(out[["timestamp"]], f, on="timestamp", direction="backward")
        out["funding"] = merged["funding_rate"].values
    return out

def fade_signals(data, spike_atr, volume_ratio, use_funding):
    """+1 = LONG (fade a down-spike), -1 = SHORT (fade an up-spike), 0 = nothing."""
    base = (data["range_atr"] >= spike_atr) & (data["volume_ratio"] >= volume_ratio)
    up = data["spike_up"]
    if use_funding:
        t = CONFIG.funding_threshold
        # up-spike + longs crowded (funding > t)  -> short fade; down-spike + shorts crowded -> long fade
        short_ok = up & (data["funding"] > t)
        long_ok = (~up) & (data["funding"] < -t)
    else:
        short_ok, long_ok = up, ~up
    sig = np.where(base & short_ok, -1, np.where(base & long_ok, 1, 0))
    return pd.Series(sig, index=data.index)
