from dataclasses import dataclass

@dataclass(frozen=True)
class Config:
    base_url: str = "https://contract.mexc.com"
    interval: str = "Min15"
    candle_seconds: int = 900
    symbols_count: int = 40
    atr_period: int = 14
    volume_lookback: int = 20
    max_hold_bars: int = 32
    min_risk_pct: float = 0.001        # skip trades whose stop is closer than 0.1%
    fee_per_side: float = 0.0005
    slippage_per_side: float = 0.0002
    funding_threshold: float = 0.0001  # 0.01% per 8h counts as "crowded"
    # Backtest grid
    spike_atr_grid: tuple = (2.5, 3.5)   # candle range must be >= K x ATR
    volume_grid: tuple = (2.0, 3.0)      # volume must be >= V x average
    tp_r_grid: tuple = (1.0, 2.0)
    funding_modes: tuple = (False, True)
    min_trades_for_verdict: int = 200
    # Live scan parameters (only used if ENABLE_LIVE=true). Do NOT enable before the
    # backtest shows avg_R > 0 in BOTH halves for these exact values.
    live_spike_atr: float = 3.5
    live_volume: float = 3.0
    live_tp_r: float = 2.0
    live_use_funding: bool = True
    request_timeout: int = 25
    request_pause: float = 0.12

CONFIG = Config()
