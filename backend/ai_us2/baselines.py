from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class BaselineBundle:
    wait_quantiles: dict[str, float]
    ready_probability: float

    def predict_wait(self, frame: pd.DataFrame) -> pd.DataFrame:
        n = len(frame)
        workload = pd.to_numeric(frame.get("workload_ahead_min", pd.Series([self.wait_quantiles["p50"]] * n)), errors="coerce").fillna(self.wait_quantiles["p50"])
        servers = pd.to_numeric(frame.get("active_server_count", pd.Series([1] * n)), errors="coerce").fillna(1).clip(lower=1)
        p50 = np.maximum(0, workload / servers)
        return pd.DataFrame({
            "wait_p10": np.maximum(0, p50 + self.wait_quantiles["p10"] - self.wait_quantiles["p50"]),
            "wait_p50": p50,
            "wait_p90": np.maximum(p50, p50 + self.wait_quantiles["p90"] - self.wait_quantiles["p50"]),
        }, index=frame.index)


def fit_baselines(train: pd.DataFrame) -> BaselineBundle:
    wait = pd.to_numeric(train.get("queue_wait_if_ready_min", pd.Series([10.0])), errors="coerce").dropna()
    if wait.empty:
        wait = pd.Series([10.0])
    ready = pd.to_numeric(train.get("ready_when_called", pd.Series([1.0])), errors="coerce").dropna()
    return BaselineBundle(
        wait_quantiles={
            "p10": float(wait.quantile(0.1)),
            "p50": float(wait.quantile(0.5)),
            "p90": float(wait.quantile(0.9)),
        },
        ready_probability=float(ready.mean()) if not ready.empty else 1.0,
    )
