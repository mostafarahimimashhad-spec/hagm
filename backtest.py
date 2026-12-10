import argparse
import json
import sys
import time
from pathlib import Path
import pandas as pd
from config import CONFIG
from mexc_data import get_top_symbols, fetch_klines
from strategy import add_breakout_columns

def simulate_symbol(df, symbol, threshold, start_ts, end_ts):
    data = add_breakout_columns(df)
    data = data[(data.timestamp >= start_ts) & (data.timestamp <= end_ts)].reset_index(drop=True)
    trades = []
    i = max(CONFIG.sr_lookback, CONFIG.volume_lookback) + 1
    round_trip_cost = 2 * (CONFIG.fee_per_side + CONFIG.slippage_per_side)
    while i < len(data) - 1:
        row = data.iloc[i]
        if pd.isna(row["volume_ratio"]) or row["volume_ratio"] < threshold:
            i += 1; continue
        direction = "LONG" if row["close"] > row["resistance"] else ("SHORT" if row["close"] < row["support"] else None)
        if direction is None:
            i += 1; continue
        entry_row = data.iloc[i + 1]
        entry = float(entry_row["open"])
        stop = float(row["low"] if direction == "LONG" else row["high"])
        risk = (entry - stop) if direction == "LONG" else (stop - entry)
        if risk <= 0 or entry <= 0:
            i += 1; continue
        target = entry + CONFIG.reward_risk*risk if direction == "LONG" else entry - CONFIG.reward_risk*risk
        exit_index = min(i + CONFIG.max_hold_bars, len(data)-1)
        exit_price = float(data.iloc[exit_index]["close"]); reason = "TIME"
        for j in range(i+1, exit_index+1):
            bar = data.iloc[j]
            hit_sl = float(bar["low"]) <= stop if direction == "LONG" else float(bar["high"]) >= stop
            hit_tp = float(bar["high"]) >= target if direction == "LONG" else float(bar["low"]) <= target
            # If both are touched in one candle, assume the stop was hit first.
            if hit_sl:
                exit_price, reason, exit_index = stop, "SL", j; break
            if hit_tp:
                exit_price, reason, exit_index = target, "TP", j; break
        gross = ((exit_price-entry)/entry) if direction == "LONG" else ((entry-exit_price)/entry)
        net = gross - round_trip_cost
        trades.append({"symbol":symbol,"direction":direction,"signal_time":int(row.timestamp),
            "entry_time":int(entry_row.timestamp),"entry":entry,"stop":stop,"target":target,
            "exit":exit_price,"exit_reason":reason,"volume_ratio":float(row.volume_ratio),
            "gross_return_pct":gross*100,"net_return_pct":net*100,"R_net":net/(risk/entry)})
        i = exit_index + 1
    return trades

def summarize(trades, period, threshold):
    if not trades:
        return {"period":period,"volume_threshold":threshold,"trades":0,"win_rate_pct":0,"net_return_pct_sum":0,"profit_factor":0,"avg_R":0,"max_drawdown_pct":0,"long_trades":0,"short_trades":0}
    frame = pd.DataFrame(trades).sort_values("entry_time")
    wins = frame.loc[frame.net_return_pct > 0,"net_return_pct"]
    losses = frame.loc[frame.net_return_pct <= 0,"net_return_pct"]
    pf = float(wins.sum()/abs(losses.sum())) if abs(losses.sum()) else "inf"
    equity = (1+frame.net_return_pct/100).cumprod(); dd=(equity/equity.cummax()-1)*100
    return {"period":period,"volume_threshold":threshold,"trades":int(len(frame)),
        "win_rate_pct":round(float((frame.net_return_pct>0).mean()*100),2),
        "net_return_pct_sum":round(float(frame.net_return_pct.sum()),3),
        "profit_factor":round(pf,3) if isinstance(pf,float) else pf,
        "avg_R":round(float(frame.R_net.mean()),3),"max_drawdown_pct":round(float(dd.min()),3),
        "long_trades":int((frame.direction=="LONG").sum()),"short_trades":int((frame.direction=="SHORT").sum())}

def run(symbols_count=40, output="reports"):
    outdir=Path(output); outdir.mkdir(parents=True,exist_ok=True)
    now=int(time.time()); year_start=now-365*86400; month_start=now-30*86400
    symbols=get_top_symbols(symbols_count); print(f"Selected {len(symbols)} symbols")
    if not symbols:
        raise SystemExit("FATAL: no symbols selected - refusing to write an empty report.")
    data_by_symbol={}; failed={}
    for n,symbol in enumerate(symbols,1):
        print(f"[{n}/{len(symbols)}] {symbol}")
        try:
            df=fetch_klines(symbol,year_start-40*CONFIG.candle_seconds,now)
            if len(df)>=100: data_by_symbol[symbol]=df
            else: failed[symbol]=f"only {len(df)} candles"; print(f"Skip {symbol}: only {len(df)} candles")
        except Exception as exc: failed[symbol]=str(exc); print(f"ERROR {symbol}: {exc}")
    min_ok=max(1,len(symbols)//2)
    if len(data_by_symbol)<min_ok:
        raise SystemExit(f"FATAL: only {len(data_by_symbol)}/{len(symbols)} symbols downloaded (need >= {min_ok}). "
                         f"First errors: {dict(list(failed.items())[:3])}")
    print(f"Downloaded {len(data_by_symbol)}/{len(symbols)} symbols; candles per symbol (median): "
          f"{int(pd.Series([len(d) for d in data_by_symbol.values()]).median())}")
    summaries=[]; report={"source":"MEXC Futures","timeframe":"15m","symbols_requested":symbols_count,
        "symbols_downloaded":len(data_by_symbol),"symbols_failed":failed,"strategy":{"support_resistance_lookback":20,"volume_average_lookback":20,
        "volume_thresholds":list(CONFIG.volume_thresholds),"take_profit_R":CONFIG.reward_risk,"max_hold_bars":CONFIG.max_hold_bars,
        "fee_per_side":CONFIG.fee_per_side,"slippage_per_side":CONFIG.slippage_per_side},"results":[]}
    for threshold in CONFIG.volume_thresholds:
        for period,start in (("365d",year_start),("30d",month_start)):
            trades=[]
            for symbol,df in data_by_symbol.items(): trades.extend(simulate_symbol(df,symbol,threshold,start,now))
            summary=summarize(trades,period,threshold); summaries.append(summary); report["results"].append(summary)
            pd.DataFrame(trades).to_csv(outdir/f"trades_{period}_vol{threshold:g}.csv",index=False)
            print(summary)
    pd.DataFrame(summaries).to_csv(outdir/"summary.csv",index=False)
    loosest=min(CONFIG.volume_thresholds)
    year=[x for x in summaries if x["period"]=="365d" and x["volume_threshold"]==loosest]
    if year and year[0]["trades"]==0:
        raise SystemExit("FATAL: 0 trades in the 365d backtest at the loosest threshold - data or logic is broken, not a real result.")
    (outdir/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--symbols",type=int,default=CONFIG.symbols_count); parser.add_argument("--output",default="reports")
    args=parser.parse_args(); run(args.symbols,args.output)
