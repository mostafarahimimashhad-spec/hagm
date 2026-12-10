import argparse
import itertools
import json
import time
from pathlib import Path
import numpy as np
import pandas as pd
from config import CONFIG
from mexc_data import get_top_symbols, fetch_klines, fetch_funding_history
from strategy import add_spike_columns, fade_signals

def simulate_symbol(data, signals, tp_r, start_ts, symbol=""):
    o, h, l, c = (data[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    ts = data["timestamp"].to_numpy()
    sig = signals.to_numpy()
    n = len(data)
    cost = 2 * (CONFIG.fee_per_side + CONFIG.slippage_per_side)
    trades = []
    i = max(CONFIG.atr_period, CONFIG.volume_lookback) + 2
    while i < n - 1:
        if sig[i] == 0 or ts[i] < start_ts:
            i += 1
            continue
        long = sig[i] > 0
        entry = o[i + 1]
        stop = l[i] if long else h[i]           # beyond the spike extreme
        risk = (entry - stop) if long else (stop - entry)
        if entry <= 0 or risk <= 0 or risk / entry < CONFIG.min_risk_pct:
            i += 1
            continue
        target = entry + tp_r * risk if long else entry - tp_r * risk
        last = min(i + 1 + CONFIG.max_hold_bars, n - 1)
        exit_price, reason, exit_idx = c[last], "TIME", last
        for j in range(i + 1, last + 1):
            hit_sl = l[j] <= stop if long else h[j] >= stop
            hit_tp = h[j] >= target if long else l[j] <= target
            if hit_sl:                           # both in one candle -> assume stop first
                exit_price, reason, exit_idx = stop, "SL", j
                break
            if hit_tp:
                exit_price, reason, exit_idx = target, "TP", j
                break
        gross = (exit_price - entry) / entry if long else (entry - exit_price) / entry
        net = gross - cost
        trades.append({"symbol": symbol, "direction": "LONG" if long else "SHORT",
                       "signal_time": int(ts[i]), "entry_time": int(ts[i + 1]),
                       "entry": float(entry), "stop": float(stop), "target": float(target),
                       "exit": float(exit_price), "exit_reason": reason,
                       "gross_return_pct": gross * 100, "net_return_pct": net * 100,
                       "R_net": net / (risk / entry)})
        i = exit_idx + 1
    return trades

def summarize(trades, label):
    base = dict(label)
    if not trades:
        return {**base, "trades": 0, "win_rate_pct": 0, "profit_factor": 0, "avg_R": 0,
                "avg_R_first_half": 0, "avg_R_second_half": 0, "net_return_pct_sum": 0}
    f = pd.DataFrame(trades).sort_values("entry_time").reset_index(drop=True)
    r = f["R_net"].to_numpy()
    half = len(r) // 2
    wins, losses = r[r > 0].sum(), -r[r <= 0].sum()
    return {**base, "trades": int(len(f)),
            "win_rate_pct": round(float((r > 0).mean() * 100), 2),
            "profit_factor": round(float(wins / losses), 3) if losses else None,
            "avg_R": round(float(r.mean()), 3),
            "avg_R_first_half": round(float(r[:half].mean()), 3) if half else None,
            "avg_R_second_half": round(float(r[half:].mean()), 3),
            "net_return_pct_sum": round(float(f["net_return_pct"].sum()), 3)}

def is_trustworthy(row):
    return (row["period"] == "365d" and row["trades"] >= CONFIG.min_trades_for_verdict
            and (row["avg_R_first_half"] or 0) > 0 and row["avg_R_second_half"] > 0)

def run(symbols_count=40, output="reports"):
    outdir = Path(output)
    outdir.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    year_start, month_start = now - 365 * 86400, now - 30 * 86400
    symbols = get_top_symbols(symbols_count)
    print(f"Selected {len(symbols)} symbols")
    if not symbols:
        raise SystemExit("FATAL: no symbols selected - refusing to write an empty report.")
    prepared, failed, no_funding = {}, {}, []
    for n, symbol in enumerate(symbols, 1):
        print(f"[{n}/{len(symbols)}] {symbol}")
        try:
            df = fetch_klines(symbol, year_start - 40 * CONFIG.candle_seconds, now)
            if len(df) < 100:
                failed[symbol] = f"only {len(df)} candles"
                continue
            try:
                funding = fetch_funding_history(symbol, year_start - 86400)
            except Exception as exc:
                print(f"funding failed for {symbol}: {exc}")
                funding = None
            if funding is None or len(funding) == 0:
                no_funding.append(symbol)
            prepared[symbol] = add_spike_columns(df, funding)
        except Exception as exc:
            failed[symbol] = str(exc)
            print(f"ERROR {symbol}: {exc}")
    min_ok = max(1, len(symbols) // 2)
    if len(prepared) < min_ok:
        raise SystemExit(f"FATAL: only {len(prepared)}/{len(symbols)} symbols downloaded (need >= {min_ok}). "
                         f"First errors: {dict(list(failed.items())[:3])}")
    if len(no_funding) > len(prepared) // 2:
        print(f"WARNING: funding data missing for {len(no_funding)} symbols; funding-filter rows are unreliable.")

    summaries, all_trades = [], []
    for k, v, tp, uf in itertools.product(CONFIG.spike_atr_grid, CONFIG.volume_grid,
                                          CONFIG.tp_r_grid, CONFIG.funding_modes):
        cfg_id = f"atr{k:g}_vol{v:g}_tp{tp:g}_fund{int(uf)}"
        for period, start in (("365d", year_start), ("30d", month_start)):
            trades = []
            for symbol, data in prepared.items():
                sig = fade_signals(data, k, v, uf)
                trades.extend(simulate_symbol(data, sig, tp, start, symbol))
            label = {"config": cfg_id, "period": period, "spike_atr": k, "volume_ratio": v,
                     "tp_R": tp, "funding_filter": uf}
            summaries.append(summarize(trades, label))
            if period == "365d":
                all_trades.extend({**t, "config": cfg_id} for t in trades)
        print(summaries[-2])

    pd.DataFrame(summaries).to_csv(outdir / "summary.csv", index=False)
    pd.DataFrame(all_trades).to_csv(outdir / "trades_365d_all_configs.csv", index=False)
    loosest = [s for s in summaries if s["period"] == "365d" and s["spike_atr"] == min(CONFIG.spike_atr_grid)
               and s["volume_ratio"] == min(CONFIG.volume_grid) and not s["funding_filter"]]
    if loosest and max(s["trades"] for s in loosest) == 0:
        raise SystemExit("FATAL: 0 trades in the 365d backtest at the loosest setting - data or logic is broken.")
    good = [s["config"] for s in summaries if is_trustworthy(s)]
    verdict = ("Configs with avg_R>0 in BOTH halves and enough trades: " + ", ".join(good)) if good \
        else "NO config is profitable in both halves with enough trades. Do not trade this."
    print("VERDICT:", verdict)
    report = {"source": "MEXC Futures", "timeframe": "15m", "symbols_requested": symbols_count,
              "symbols_downloaded": len(prepared), "symbols_failed": failed,
              "symbols_without_funding": no_funding,
              "costs": {"fee_per_side": CONFIG.fee_per_side, "slippage_per_side": CONFIG.slippage_per_side},
              "verdict": verdict, "results": summaries}
    (outdir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--symbols", type=int, default=CONFIG.symbols_count)
    p.add_argument("--output", default="reports")
    a = p.parse_args()
    run(a.symbols, a.output)
