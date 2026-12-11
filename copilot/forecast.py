"""Monthly spend forecast with a backtest and prediction intervals.

Lesson built in: AI (GPU) spend started ramping in June 2026 and does not follow the
ski-season pattern. One seasonal model on the whole bill misses it. Forecasting the
AI line as its own driver, next to a seasonal model for everything else, fixes that.
"""
import json

import numpy as np
import pandas as pd

from . import data

HORIZON = 12
AI_RAMP_MONTHS = 6        # assumption: AI keeps its recent slope for 6 more months, then holds
AI_BAND = 0.30            # +/-30% band on the AI line (no history to learn its error from)


def monthly_series(cost_col="EffectiveCost", eligible_only=False) -> pd.DataFrame:
    b = data.bill()
    if eligible_only:
        b = b[(b.ServiceName == "Amazon Elastic Compute Cloud") & (b.ConsumedUnit == "Hours")]
    gpu = b.SkuId.fillna("").str.match(r"^(g|p)\d")
    m = pd.DataFrame({
        "total": b.groupby("Month")[cost_col].sum(),
        "ai": b[gpu].groupby("Month")[cost_col].sum(),
    }).fillna(0.0)
    m["base"] = m.total - m.ai
    return m


def _seasonal_fit(y: pd.Series, horizon: int, ridge=1.0) -> np.ndarray:
    """log(y) = a + b*t + month effect (ridge-shrunk). Returns point forecasts."""
    t = np.arange(len(y))
    months = np.array([p.month for p in y.index])
    X = np.column_stack([np.ones(len(y)), t] + [(months == k).astype(float) for k in range(1, 13)])
    pen = np.diag([0, 0] + [ridge] * 12)
    beta = np.linalg.solve(X.T @ X + pen, X.T @ np.log(y.values))
    ft = np.arange(len(y), len(y) + horizon)
    fm = np.array([(y.index[-1] + h).month for h in range(1, horizon + 1)])
    Xf = np.column_stack([np.ones(horizon), ft] + [(fm == k).astype(float) for k in range(1, 13)])
    return np.exp(Xf @ beta)


def _ai_path(ai: pd.Series, horizon: int) -> np.ndarray:
    recent = ai.iloc[-4:]
    if recent.iloc[0] <= 0 or recent.iloc[-1] / max(recent.iloc[0], 1) < 1.15:
        return np.full(horizon, ai.iloc[-1])        # no ramp: hold the level
    slope = np.polyfit(np.arange(4), recent.values, 1)[0]
    steps = np.minimum(np.arange(1, horizon + 1), AI_RAMP_MONTHS)
    return ai.iloc[-1] + slope * steps


def predict(m: pd.DataFrame, horizon: int, model: str) -> np.ndarray:
    if model == "naive":
        return np.full(horizon, m.total.iloc[-1])
    if model == "seasonal_naive":
        growth = m.total.iloc[-12:].sum() / m.total.iloc[-24:-12].sum() if len(m) >= 24 else 1.0
        last_year = m.total.iloc[-12:].values
        return np.array([last_year[h % 12] for h in range(horizon)]) * growth
    if model == "seasonal_total":
        return _seasonal_fit(m.total, horizon)
    if model == "seasonal_plus_ai_driver":
        return _seasonal_fit(m.base, horizon) + _ai_path(m.ai, horizon)
    raise ValueError(model)


MODELS = ["naive", "seasonal_total", "seasonal_plus_ai_driver"]  # seasonal_naive needs 24 months of training


def backtest(m: pd.DataFrame, min_train=14, max_h=3) -> pd.DataFrame:
    rows = []
    for k in range(min_train, len(m)):
        train = m.iloc[:k]
        for model in MODELS:
            p = predict(train, max_h, model)
            for h in range(max_h):
                if k + h < len(m):
                    a = m.total.iloc[k + h]
                    rows.append({"origin": str(m.index[k - 1]), "model": model, "h": h + 1,
                                 "month": str(m.index[k + h]), "actual": a, "forecast": p[h],
                                 "ape": abs(p[h] / a - 1), "ratio": a / p[h]})
    return pd.DataFrame(rows)


def run(cost_col="EffectiveCost", eligible_only=False) -> dict:
    m = monthly_series(cost_col, eligible_only)
    bt = backtest(m)
    score = bt.groupby("model").ape.mean().sort_values()
    # score the last 6 months separately: that is where the AI ramp lives
    recent = bt[bt.month >= "2026-06"].groupby("model").ape.mean().sort_values()
    best = "seasonal_plus_ai_driver"
    q10, q90 = np.quantile(bt[bt.model == best].ratio, [0.10, 0.90])
    q10, q90 = min(q10, 0.96), max(q90, 1.04)    # never narrower than +/-4%
    base = _seasonal_fit(m.base, HORIZON)
    ai = _ai_path(m.ai, HORIZON)
    idx = pd.period_range(m.index[-1] + 1, periods=HORIZON, freq="M")
    fc = pd.DataFrame({"month": idx.astype(str), "p50": base + ai,
                       "p10": base * q10 + ai * (1 - AI_BAND), "p90": base * q90 + ai * (1 + AI_BAND),
                       "ai_p50": ai, "base_p50": base})
    return {
        "history": [{"month": str(i), "total": round(r.total, 2), "ai": round(r.ai, 2)} for i, r in m.iterrows()],
        "backtest_mape_all": {k: round(float(v), 4) for k, v in score.items()},
        "backtest_mape_since_jun_2026": {k: round(float(v), 4) for k, v in recent.items()},
        "interval_ratio_q10_q90": [round(float(q10), 4), round(float(q90), 4)],
        "forecast": fc.round(2).to_dict("records"),
        "next_12_months_p50": round(float(fc.p50.sum()), 2),
        "next_12_months_p10": round(float(fc.p10.sum()), 2),
        "next_12_months_p90": round(float(fc.p90.sum()), 2),
    }


if __name__ == "__main__":
    r = run()
    print(json.dumps({k: v for k, v in r.items() if k not in ("history", "forecast")}, indent=1))
    print(pd.DataFrame(r["forecast"]).round(0).to_string())
