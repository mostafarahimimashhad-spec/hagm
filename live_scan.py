import os, time, requests
from config import CONFIG
from mexc_data import get_top_symbols, fetch_recent_klines
from strategy import signal_for_latest_closed

def send_telegram(message):
    token=os.getenv("TELEGRAM_TOKEN"); chat_id=os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Telegram secrets missing; printing signal instead."); print(message); return
    r=requests.post(f"https://api.telegram.org/bot{token}/sendMessage",data={"chat_id":chat_id,"text":message},timeout=20); r.raise_for_status()

def main():
    for symbol in get_top_symbols(CONFIG.symbols_count):
        try:
            df=fetch_recent_klines(symbol,80)
            for threshold in (2.0,1.5,1.0):
                signal=signal_for_latest_closed(df,threshold)
                if signal:
                    msg=(f"VOLUME BREAKOUT | {symbol}\nجهت: {signal['direction']}\nبسته‌شدن: {signal['close']}\n"
                         f"سطح شکسته‌شده: {signal['level']}\nحجم: {signal['volume_ratio']:.2f}x میانگین\n"
                         f"حداقل آستانه: {threshold:.1f}x\nتایم‌فریم: 15m | MEXC Futures\nسفارش خودکار ثبت نمی‌شود.")
                    send_telegram(msg); break
        except Exception as exc: print(f"{symbol}: {exc}")
        time.sleep(CONFIG.request_pause)

if __name__=="__main__": main()
