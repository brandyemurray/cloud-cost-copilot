"""Log storage scenario: keep real-time security logs in Splunk, store the rest in Snowflake.

Every price here except CloudWatch ingest is an ASSUMPTION, labeled as such. The point is
the shape of the decision (which logs need real-time search, which only need storage and
occasional queries), not a vendor quote. Change the numbers below and re-run.
"""
import json

import pandas as pd

from . import data
from .generate import ASSUME

SCENARIO = {
    "keep_in_splunk_share": 0.25,          # security alerting + real-time ops search
    "snowflake_storage_per_tb_month": 23.0, # assumption: capacity storage price
    "compression_ratio": 5.0,              # raw JSON logs compress well in columnar storage
    "retention_months": 12,
    "credit_price": 3.0,                   # assumption: $ per Snowflake credit
    "load_credits_per_day": 2.0,           # X-Small warehouse, ~2 hours of loading
    "query_credits_per_day": 3.0,          # X-Small warehouse, ~3 hours of searches/reports
}
SPLUNK_PRICE_RANGE = [0.25, 0.40, 0.60]    # $ per GB, illustrative


def scenario() -> dict:
    b = data.bill()
    last12 = b[b.ChargePeriodStart > data.AS_OF - pd.Timedelta(days=365)]
    splunk = last12[last12.ServiceName == "Splunk Cloud"]
    gb_year = float(splunk.ConsumedQuantity.sum())
    moved_gb = gb_year * (1 - SCENARIO["keep_in_splunk_share"])
    # storage: average of a 12-month rolling window = one year of compressed logs at steady state
    stored_tb = moved_gb / 1024 / SCENARIO["compression_ratio"]
    storage = stored_tb * SCENARIO["snowflake_storage_per_tb_month"] * 12
    compute = (SCENARIO["load_credits_per_day"] + SCENARIO["query_credits_per_day"]) * 365 * SCENARIO["credit_price"]
    snowflake = storage + compute
    rows = []
    for price in SPLUNK_PRICE_RANGE:
        splunk_cost = gb_year * price
        avoided = moved_gb * price
        rows.append({"splunk_price_per_gb": price, "splunk_annual_cost_today": round(splunk_cost, 0),
                     "splunk_cost_avoided": round(avoided, 0), "snowflake_annual_cost": round(snowflake, 0),
                     "net_annual_savings": round(avoided - snowflake, 0)})
    return {
        "splunk_gb_last_12_months": round(gb_year, 0),
        "moved_gb_per_year": round(moved_gb, 0),
        "snowflake_storage_tb_steady_state": round(stored_tb, 1),
        "snowflake_storage_cost": round(storage, 0),
        "snowflake_compute_cost": round(compute, 0),
        "assumptions": {**SCENARIO, "splunk_price_in_bill": ASSUME["splunk_price_per_gb"]},
        "sensitivity": rows,
    }


if __name__ == "__main__":
    print(json.dumps(scenario(), indent=1))
