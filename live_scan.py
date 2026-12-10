import os
import time
import requests
from config import CONFIG
from mexc_data import get_top_symbols, fetch_recent_klines, fetch_funding_history
from strategy import add_spike_columns, fade_signals

def send_telegram(message):
    token, chat_id = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Telegram secrets missing; printing signal instead.")
        print(message)
        return
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat_id, "text": message}, timeout=20)
    r.raise_for_status()

def build_signal(symbol, df, funding):
    """Signal on the latest closed candle, or None."""
    data = add_spike_columns(df, funding)
    sig = fade_signals(data, CONFIG.live_spike_atr, CONFIG.live_volume, CONFIG.live_use_funding).iloc[-1]
    if sig == 0:
        return None
    row = data.iloc[-1]
    long = sig > 0
    entry = float(row["close"])                    # reference; real entry = next candle open
    stop = float(row["low"] if long else row["high"])
    risk = abs(entry - stop)
    if risk / entry < CONFIG.min_risk_pct:
        return None
    target = entry + CONFIG.live_tp_r * risk if long else entry - CONFIG.live_tp_r * risk
    return {"symbol": symbol, "direction": "LONG" if long else "SHORT", "entry": entry, "stop": stop,
            "target": target, "range_atr": float(row["range_atr"]), "volume_ratio": float(row["volume_ratio"]),
            "funding": None if row["funding"] != row["funding"] else float(row["funding"]),
            "timestamp": int(row["timestamp"])}

def main():
    now = int(time.time())
    for symbol in get_top_symbols(CONFIG.symbols_count):
        try:
            df = fetch_recent_klines(symbol, 80)
            if df.empty or now - (int(df.iloc[-1]["timestamp"]) + CONFIG.candle_seconds) > 1000:
                continue                            # last closed candle is not fresh -> avoid duplicates
            funding = fetch_funding_history(symbol, now - 3 * 86400) if CONFIG.live_use_funding else None
            s = build_signal(symbol, df, funding)
            if s:
                fr = "-" if s["funding"] is None else f"{s['funding'] * 100:.4f}%"
                send_telegram(
                    f"SPIKE FADE | {symbol}\nجهت: {s['direction']} (خلاف اسپایک)\n"
                    f"ورود مرجع: {s['entry']}\nحد ضرر: {s['stop']}\nحد سود ({CONFIG.live_tp_r:g}R): {s['target']:.6g}\n"
                    f"رنج: {s['range_atr']:.1f}x ATR | حجم: {s['volume_ratio']:.1f}x | فاندینگ: {fr}\n"
                    f"تایم‌فریم: 15m | MEXC Futures\nسفارش خودکار ثبت نمی‌شود.")
        except Exception as exc:
            print(f"{symbol}: {exc}")
        time.sleep(CONFIG.request_pause)

if __name__ == "__main__":
    main()
