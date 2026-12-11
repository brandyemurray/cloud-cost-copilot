"""Derive a pricing and mix catalog from the FinOps Foundation FOCUS 1.0 sample.

The sample is anonymized real billing data (CC BY 4.0). We use it for what it is
good at: which instance types appear, their on-demand list prices, the region mix,
the tag structure, and how much of the bill is untagged. The sample itself is a
100,000-row slice, so its dollar totals are tiny and are not used as spend levels.
"""
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "reference" / "focus_sample_100000.csv.gz"
CATALOG = ROOT / "data" / "catalog.json"

INSTANCE_RE = r"On Demand (?:Linux|Windows|RHEL|SUSE)? ?(\S+) Instance Hour"


def build_catalog(sample_path: Path = SAMPLE) -> dict:
    df = pd.read_csv(sample_path, low_memory=False)
    aws = df[df.ProviderName == "AWS"]

    match = INSTANCE_RE.replace("(\\S+)", "\\S+")
    hours = aws[aws.ChargeDescription.str.contains(match, na=False, regex=True)].copy()
    hours["itype"] = hours.ChargeDescription.str.extract(INSTANCE_RE)[0]
    hours = hours[hours.ListUnitPrice > 0]
    inst = (hours.groupby("itype")
                 .agg(hours=("ConsumedQuantity", "sum"), price=("ListUnitPrice", "median"))
                 .sort_values("hours", ascending=False))
    inst = inst[inst.hours >= 10]  # keep types with real usage behind them
    instances = {k: {"price_per_hour": round(float(v.price), 4),
                     "weight": round(float(v.hours / inst.hours.sum()), 5),
                     "gpu": bool(re.match(r"^(g|p)\d", k))}
                 for k, v in inst.iterrows()}

    regions = (aws.RegionId.value_counts(normalize=True).head(6).round(4).to_dict())

    tags = df.Tags.dropna().map(json.loads)
    tag_keys = sorted({k for t in tags for k in t})
    env_mix = pd.Series([t.get("environment") for t in tags]).value_counts(normalize=True).round(4).to_dict()

    # Untagged share by row and by cost: a real-world signal for chargeback.
    untagged_rows = float(df.Tags.isna().mean())
    usage = df[(df.ChargeCategory.str.lower() == "usage") & (df.BilledCost > 0)]
    untagged_cost = float(usage.loc[usage.Tags.isna(), "BilledCost"].sum() / usage.BilledCost.sum())

    svc_mix = (aws.groupby("ServiceCategory").BilledCost.sum() / aws.BilledCost.sum()).round(4).to_dict()

    # Storage unit prices straight from the SKU descriptions.
    def unit_price(pattern):
        rows = aws[aws.ChargeDescription.str.contains(pattern, na=False, regex=True) & (aws.ListUnitPrice > 0)]
        return round(float(rows.ListUnitPrice.median()), 4) if len(rows) else None

    storage = {
        "ebs_gp2_gb_month": unit_price(r"General Purpose SSD \(gp2\)"),
        "ebs_gp3_gb_month": unit_price(r"General Purpose SSD \(gp3\)"),
        "snapshot_gb_month": unit_price(r"snapshot data stored"),
        "data_transfer_out_gb": unit_price(r"per GB - first 10 TB / month data transfer out"),
    }

    return {
        "source": "FinOps Foundation FOCUS-Sample-Data, FOCUS-1.0/focus_sample_100000.csv.gz (CC BY 4.0)",
        "rows_in_sample": int(len(df)),
        "providers": df.ProviderName.value_counts().to_dict(),
        "instances": instances,
        "regions": regions,
        "tag_keys": tag_keys,
        "environment_mix": env_mix,
        "untagged_share_rows": round(untagged_rows, 4),
        "untagged_share_cost": round(untagged_cost, 4),
        "aws_service_category_mix": svc_mix,
        "storage_prices": storage,
    }


def load_catalog() -> dict:
    if not CATALOG.exists():
        CATALOG.write_text(json.dumps(build_catalog(), indent=2))
    return json.loads(CATALOG.read_text())


if __name__ == "__main__":
    cat = build_catalog()
    CATALOG.write_text(json.dumps(cat, indent=2))
    print(f"{len(cat['instances'])} instance types, untagged rows {cat['untagged_share_rows']:.1%}, "
          f"untagged cost {cat['untagged_share_cost']:.1%}")
    print(cat["storage_prices"])
