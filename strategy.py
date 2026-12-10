import numpy as np
import pandas as pd
from config import CONFIG

def add_breakout_columns(df):
    out = df.copy()
    # All reference levels and volume averages are based only on prior completed candles.
    out["resistance"] = out["high"].shift(1).rolling(CONFIG.sr_lookback).max()
    out["support"] = out["low"].shift(1).rolling(CONFIG.sr_lookback).min()
    out["avg_volume"] = out["volume"].shift(1).rolling(CONFIG.volume_lookback).mean()
    out["volume_ratio"] = out["volume"] / out["avg_volume"].replace(0, np.nan)
    out["long_signal"] = (out["close"] > out["resistance"]) & (out["volume_ratio"] >= 1.0)
    out["short_signal"] = (out["close"] < out["support"]) & (out["volume_ratio"] >= 1.0)
    return out

def signal_for_latest_closed(df, threshold):
    if len(df) < max(CONFIG.sr_lookback, CONFIG.volume_lookback) + 2:
        return None
    row = add_breakout_columns(df).iloc[-1]
    if pd.isna(row["volume_ratio"]) or row["volume_ratio"] < threshold:
        return None
    if bool(row["long_signal"]):
        return {"direction":"LONG", "level":float(row["resistance"]), "volume_ratio":float(row["volume_ratio"]), "close":float(row["close"])}
    if bool(row["short_signal"]):
        return {"direction":"SHORT", "level":float(row["support"]), "volume_ratio":float(row["volume_ratio"]), "close":float(row["close"])}
    return None
