"""Commitment planner: how much Compute Savings Plan to hold.

A Savings Plan is an hourly promise ($C per hour for a term) in exchange for a discount.
Too much commitment -> you pay for capacity you don't use. Too little -> on-demand prices.

Rule written before looking at results:
  hold commitment no higher than the P10 trough of forecast eligible spend, measured at the
  daily low point of each month, AFTER planned cleanup. Then compare to committing first.
"""
import json

import numpy as np
import pandas as pd

from . import data, forecast
from .generate import ASSUME
from .waste import find_waste

D = ASSUME["savings_plan_discount"]


def eligible_daily() -> pd.Series:
    b = data.bill()
    e = b[(b.ServiceName == "Amazon Elastic Compute Cloud") & (b.ConsumedUnit == "Hours")]
    return e.groupby("ChargePeriodStart").ListCost.sum()


def trough_factor() -> pd.Series:
    """By calendar month: lowest-day spend / average-day spend, from the last 12 months."""
    d = eligible_daily()
    d = d[d.index > data.AS_OF - pd.Timedelta(days=365)]
    g = d.groupby(d.index.month)
    return (g.quantile(0.05) / g.mean()).rename("trough")


def eligible_forecast() -> pd.DataFrame:
    r = forecast.run(cost_col="ListCost", eligible_only=True)
    f = pd.DataFrame(r["forecast"])
    f["days"] = [pd.Period(m).days_in_month for m in f.month]
    tf = trough_factor()
    f["trough"] = [tf[pd.Period(m).month] for m in f.month]
    for q in ("p10", "p50", "p90"):
        f[f"{q}_hourly"] = f[q] / (f.days * 24)
    return f


def annual_cost(commit_hr: float, hourly_od: np.ndarray, days: np.ndarray) -> tuple[float, float]:
    """Cost with commitment C ($/h). C covers C/(1-D) of on-demand spend each hour."""
    cover = commit_hr / (1 - D)
    hours = days * 24
    cost = (commit_hr + np.maximum(0, hourly_od - cover)) * hours
    used = np.minimum(hourly_od, cover) * (1 - D) * hours
    util = used.sum() / (commit_hr * hours.sum()) if commit_hr > 0 else 1.0
    return float(cost.sum()), float(util)


def cleanup_hourly_reduction() -> float:
    """On-demand $/hour that planned compute cleanup removes (idle, downsize, schedule, upgrade)."""
    f = find_waste()
    compute = f[f.Rule.isin(["W01", "W02", "W05", "W06"])]
    b = data.bill()
    recent = b[(b.ChargePeriodStart > data.AS_OF - pd.Timedelta(days=30)) & b.ResourceId.isin(compute.ResourceId)]
    ratio = recent.ListCost.sum() / max(recent.EffectiveCost.sum(), 1)   # effective -> on-demand dollars
    per_res = compute.groupby("ResourceId").MonthlySavings.max()          # no double counting
    return float(per_res.sum() * ratio / (30.4 * 24))


def plan() -> dict:
    f = eligible_forecast()
    days = f.days.to_numpy()
    cut = cleanup_hourly_reduction()
    gen = json.loads((data.OUT / "generation.json").read_text())
    existing = gen["savings_plan_commit_per_hour"]

    def scen(q, after_cleanup):
        h = f[f"{q}_hourly"].to_numpy() - (cut if after_cleanup else 0)
        return np.maximum(h, 0)

    def recommend(after_cleanup):
        low = scen("p10", after_cleanup) * f.trough.to_numpy()
        return round(float(low.min() * (1 - D)), 2)   # cover the lowest P10 day, as commitment $/h

    rec_after = recommend(True)
    rec_before = recommend(False)

    curve = []
    top = rec_before * 1.6
    for c in np.linspace(0, top, 33):
        row = {"commit_per_hour": round(float(c), 2)}
        for q in ("p10", "p50", "p90"):
            od = scen(q, True)
            base, _ = annual_cost(0, od, days)
            cost, util = annual_cost(c, od, days)
            row[f"savings_{q}"] = round(base - cost, 2)
            row[f"utilization_{q}"] = round(util, 4)
        curve.append(row)

    def outcome(c):
        o = {}
        for q in ("p10", "p50", "p90"):
            od = scen(q, True)
            base, _ = annual_cost(0, od, days)
            cost, util = annual_cost(c, od, days)
            o[q] = {"annual_savings": round(base - cost, 2), "utilization": round(util, 4),
                    "unused_commitment": round(float((1 - util) * c * days.sum() * 24), 2)}
        return o

    return {
        "assumed_discount": D,
        "existing_commit_per_hour": existing,
        "cleanup_removes_on_demand_per_hour": round(cut, 2),
        "recommended_commit_per_hour": rec_after,
        "additional_to_buy_per_hour": round(max(0.0, rec_after - existing), 2),
        "recommended": outcome(rec_after),
        "sized_before_cleanup_per_hour": rec_before,
        "sized_before_cleanup": outcome(rec_before),
        "trough_factor_by_month": {int(k): round(float(v), 3) for k, v in trough_factor().items()},
        "curve": curve,
    }


if __name__ == "__main__":
    p = plan()
    print(json.dumps({k: v for k, v in p.items() if k != "curve"}, indent=1))
