from dataclasses import dataclass

@dataclass(frozen=True)
class Config:
    base_url: str = "https://contract.mexc.com"
    interval: str = "Min15"
    candle_seconds: int = 900
    symbols_count: int = 40
    sr_lookback: int = 20
    volume_lookback: int = 20
    volume_thresholds: tuple = (1.0, 1.5, 2.0)
    reward_risk: float = 2.0
    max_hold_bars: int = 96
    fee_per_side: float = 0.0005
    slippage_per_side: float = 0.0002
    request_timeout: int = 25
    request_pause: float = 0.12

CONFIG = Config()
