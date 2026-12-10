import time
import requests
import pandas as pd
from config import CONFIG

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "SpikeFadeResearch/1.0"})

def _get_json(url, params=None):
    last_error = None
    for attempt in range(5):
        try:
            response = SESSION.get(url, params=params, timeout=CONFIG.request_timeout)
            response.raise_for_status()
            payload = response.json()
            if not payload.get("success", False):
                raise RuntimeError(f"MEXC API error: {payload}")
            return payload
        except Exception as exc:
            last_error = exc
            time.sleep(1.0 + attempt * 1.5)
    raise RuntimeError(f"Request failed: {url}: {last_error}")

def _turnover(row):
    # MEXC Futures ticker: amount24 = 24h turnover (USDT), volume24 = 24h contracts.
    for key in ("amount24", "volume24", "amount", "volume"):
        try:
            value = float(row.get(key) or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return value
    return 0

def get_top_symbols(limit=None):
    limit = limit or CONFIG.symbols_count
    payload = _get_json(f"{CONFIG.base_url}/api/v1/contract/ticker")
    rows = payload.get("data") or []
    clean = []
    for row in rows:
        symbol = row.get("symbol", "")
        if not symbol.endswith("_USDT"):
            continue
        turnover = _turnover(row)
        if turnover > 0:
            clean.append((symbol, turnover))
    if not clean:
        sample = list(rows[0].keys()) if rows else "no rows"
        raise RuntimeError(f"No USDT symbols with turnover found in ticker response (fields seen: {sample})")
    clean.sort(key=lambda item: item[1], reverse=True)
    return [symbol for symbol, _ in clean[:limit]]

def fetch_klines(symbol, start_ts, end_ts):
    step = CONFIG.candle_seconds
    chunk_seconds = 1990 * step
    records = []
    cursor = int(start_ts)
    while cursor < int(end_ts):
        chunk_end = min(int(end_ts), cursor + chunk_seconds)
        payload = _get_json(
            f"{CONFIG.base_url}/api/v1/contract/kline/{symbol}",
            {"interval": CONFIG.interval, "start": cursor, "end": chunk_end},
        )
        data = payload.get("data") or {}
        for i, ts in enumerate(data.get("time", [])):
            records.append({
                "timestamp": int(ts), "open": float(data["open"][i]),
                "high": float(data["high"][i]), "low": float(data["low"][i]),
                "close": float(data["close"][i]), "volume": float(data["vol"][i]),
            })
        cursor = chunk_end + step
        time.sleep(CONFIG.request_pause)
    if not records:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(records).drop_duplicates("timestamp").sort_values("timestamp")
    df = df[(df.timestamp >= start_ts) & (df.timestamp <= end_ts)].reset_index(drop=True)
    now = int(time.time())
    return df[df.timestamp + step <= now].reset_index(drop=True)  # drop still-forming candle

def fetch_recent_klines(symbol, count=80):
    end_ts = int(time.time())
    return fetch_klines(symbol, end_ts - count * CONFIG.candle_seconds, end_ts)

def fetch_funding_history(symbol, since_ts):
    """Funding-rate settlements since `since_ts` (seconds). Columns: timestamp (s), funding_rate."""
    rows, page = [], 1
    while True:
        payload = _get_json(f"{CONFIG.base_url}/api/v1/contract/funding_rate/history",
                            {"symbol": symbol, "page_num": page, "page_size": 100})
        result = ((payload.get("data") or {}).get("resultList")) or []
        if not result:
            break
        for item in result:
            rows.append({"timestamp": int(item["settleTime"]) // 1000,
                         "funding_rate": float(item["fundingRate"])})
        if min(int(x["settleTime"]) // 1000 for x in result) < since_ts:
            break
        page += 1
        time.sleep(CONFIG.request_pause)
    if not rows:
        return pd.DataFrame(columns=["timestamp", "funding_rate"])
    return pd.DataFrame(rows).drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
