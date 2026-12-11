"""Load generated outputs once and share them."""
from functools import lru_cache
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[1] / "out"
AS_OF = pd.Timestamp("2026-11-30")


@lru_cache(maxsize=1)
def bill() -> pd.DataFrame:
    b = pd.read_parquet(OUT / "focus_billing.parquet")
    b["Month"] = b.BillingPeriodStart.dt.to_period("M")
    return b


@lru_cache(maxsize=1)
def util() -> pd.DataFrame:
    return pd.read_csv(OUT / "utilization.csv.gz", parse_dates=["UsageDate"])


@lru_cache(maxsize=1)
def inventory() -> pd.DataFrame:
    return pd.read_csv(OUT / "inventory.csv", parse_dates=["StartDate", "EndDate", "DetachedDate"])


@lru_cache(maxsize=1)
def truth() -> pd.DataFrame:
    return pd.read_csv(OUT / "waste_truth.csv")


@lru_cache(maxsize=1)
def account_map() -> dict:
    m = pd.read_csv(OUT / "account_map.csv", dtype=str)
    return dict(zip(m.SubAccountId, m.BusinessUnit))
