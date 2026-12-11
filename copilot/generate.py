"""Generate 24 months of FOCUS-format billing for a fictional company, Summit Peak Resorts.

What is real and what is synthetic:
  * Real (from the FinOps Foundation FOCUS sample, CC BY 4.0): the instance types and
    their on-demand prices, the region mix, the tag structure, the share of resources
    with no tags, and the unit prices below that were read from SKU descriptions.
  * Synthetic: the company, its fleet, how it grows, seasonality, utilization metrics,
    and the waste we plant (with ground-truth labels so the detectors can be graded).

Storage lines are billed monthly (GB-Months). Compute, databases, networking and logs
are billed daily. Hourly detail is approximated as daily cost / 24 where needed.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .catalog import load_catalog

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"

START = pd.Timestamp("2024-12-01")
END = pd.Timestamp("2026-11-30")
DAYS = pd.date_range(START, END, freq="D")
N_DAYS = len(DAYS)

# Unit prices read from SKU descriptions in the FOCUS sample.
PRICES = {
    "s3_gb_month": 0.023,          # "$0.023 per GB - first 50 TB / month of storage used"
    "logs_ingest_gb": 0.50,        # "$0.50 per GB custom log data ingested in Standard log class"
    "nat_hour": 0.045,             # "$0.045 per NAT Gateway Hour"
    "alb_hour": 0.0225,            # "$0.0225 per Application LoadBalancer-hour"
    "rds": {"db.r6g.large": 0.215, "db.m6i.large": 0.171, "db.r7g.large": 0.276, "db.m6g.large": 0.318},
}
# Modeling assumptions (not vendor quotes). Change them in one place.
ASSUME = {
    "savings_plan_discount": 0.28,       # 1-yr Compute Savings Plan vs on-demand
    "existing_sp_coverage": 0.35,        # share of Jun 2025 eligible compute already committed
    "splunk_price_per_gb": 0.40,         # illustrative per-GB equivalent of an ingest license
    "splunk_forward_share": 0.60,        # share of log volume also sent to Splunk
}

# Previous-generation types with a cheaper current-generation equivalent in the sample's price list.
PREV_GEN = {"t2.medium": "t3.medium", "t2.large": "t3.large", "t2.small": "t3a.small"}

BUSINESS_UNITS = ["lift-tickets", "rentals", "lodging", "payments",
                  "data-platform", "ml-personalization", "web-mobile", "corporate-it"]
SEASON = {12: 1.35, 1: 1.55, 2: 1.50, 3: 1.30, 4: 0.90, 5: 0.75,
          6: 0.85, 7: 0.95, 8: 0.95, 9: 0.80, 10: 0.80, 11: 1.00}


def demand_index() -> np.ndarray:
    """Ski-resort demand: winter peak, weekend bump, 1.2% monthly growth."""
    season = DAYS.month.map(SEASON).to_numpy(float)
    weekend = np.where(DAYS.dayofweek >= 5, 1.15, 1.0)
    growth = 1.012 ** ((DAYS - START).days.to_numpy() / 30.4)
    return season * weekend * growth


@dataclass
class World:
    rng: np.random.Generator
    cat: dict
    rows: list = field(default_factory=list)
    util: list = field(default_factory=list)
    inventory: list = field(default_factory=list)


def _accounts():
    acc = {}
    for i, bu in enumerate(BUSINESS_UNITS):
        acc[f"{100000000000 + i * 1111:012d}"] = bu
    acc["199999999999"] = "shared-network"
    return acc


ACCOUNTS = _accounts()
ACCOUNT_BY_BU = {v: k for k, v in ACCOUNTS.items()}


def _tags(w: World, bu, env, app, extra=None, tagged=True):
    if not tagged:
        return None
    t = {"business_unit": bu, "environment": env, "application": app}
    if extra:
        t.update(extra)
    return json.dumps(t)


def _add_rows(w: World, *, days_idx, resource_id, resource_type, service, category, desc,
              qty, unit, unit_price, bu, env, region, tags, period="day", sku="", account=None):
    days_idx = np.asarray(days_idx)
    if len(days_idx) == 0:
        return
    qty = np.asarray(qty, float)
    cost = qty * unit_price
    if period == "day":
        start = DAYS[days_idx]
        end = start + pd.Timedelta(days=1)
    else:  # monthly rows: days_idx are month-start day indexes
        start = DAYS[days_idx]
        end = start + pd.offsets.MonthBegin(1)
    w.rows.append(pd.DataFrame({
        "ChargePeriodStart": start, "ChargePeriodEnd": end,
        "BillingPeriodStart": start.to_period("M").to_timestamp(),
        "ProviderName": "AWS" if service != "Splunk Cloud" else "Splunk",
        "ChargeCategory": "Usage", "ServiceName": service, "ServiceCategory": category,
        "ResourceId": resource_id, "ResourceType": resource_type, "ChargeDescription": desc,
        "SkuId": sku, "ConsumedQuantity": qty, "ConsumedUnit": unit, "ListUnitPrice": unit_price,
        "ListCost": cost, "SubAccountId": account or ACCOUNT_BY_BU.get(bu, "199999999999"),
        "RegionId": region, "Tags": tags, "_env": env, "_bu_truth": bu,
    }))


def _pick_types(w: World, n, gpu=False):
    inst = {k: v for k, v in w.cat["instances"].items() if v["gpu"] == gpu}
    names = list(inst)
    p = np.array([inst[k]["weight"] for k in names])
    return w.rng.choice(names, size=n, p=p / p.sum())


def _region(w: World):
    r = w.cat["regions"]
    names = list(r)
    p = np.array(list(r.values()))
    return w.rng.choice(names, p=p / p.sum())


def _utilization(w: World, cls, n, dem):
    """Daily p95 CPU and memory (0-100) for an instance of a given behaviour class."""
    r = w.rng
    if cls == "idle":
        cpu = r.uniform(0.5, 4.0, n); mem = r.uniform(5, 15, n)
    elif cls == "oversized":
        cpu = r.uniform(8, 22, n); mem = r.uniform(12, 30, n)
    elif cls == "bursty":  # quiet most days, but real weekly batch peaks
        cpu = r.uniform(5, 15, n); mem = r.uniform(15, 30, n)
        peak = r.random(n) < 1 / 6
        cpu[peak] = r.uniform(70, 95, peak.sum()); mem[peak] = r.uniform(55, 80, peak.sum())
    elif cls == "gpu_idle":
        cpu = r.uniform(0.5, 3.0, n); mem = r.uniform(4, 10, n)
    else:
        base = r.uniform(35, 70)
        cpu = np.clip(base * dem / dem.mean() + r.normal(0, 6, n), 25, 98)
        mem = np.clip(cpu * r.uniform(0.7, 1.1) + r.normal(0, 5, n), 25, 95)
    return np.round(cpu, 1), np.round(mem, 1)


def _instance(w: World, rid, itype, bu, env, start_i, end_i, cls, tagged, schedule, dem, app,
              autoscale_mask=None, account=None):
    price = w.cat["instances"][itype]["price_per_hour"]
    idx = np.arange(start_i, end_i + 1)
    if autoscale_mask is not None:
        idx = idx[autoscale_mask[idx]]
    region = _region(w)
    extra = {"schedule": schedule} if schedule else None
    _add_rows(w, days_idx=idx, resource_id=rid, resource_type="instance",
              service="Amazon Elastic Compute Cloud", category="Compute",
              desc=f"${price} per On Demand Linux {itype} Instance Hour",
              qty=np.full(len(idx), 24.0), unit="Hours", unit_price=price, bu=bu, env=env,
              region=region, tags=_tags(w, bu, env, app, extra, tagged), sku=itype, account=account)
    cpu, mem = _utilization(w, cls, len(idx), dem[idx])
    w.util.append(pd.DataFrame({"ResourceId": rid, "UsageDate": DAYS[idx], "CpuP95": cpu, "MemP95": mem}))
    w.inventory.append({"ResourceId": rid, "Kind": "instance", "InstanceType": itype, "BusinessUnit": bu,
                        "Environment": env, "Tagged": tagged, "Schedule": schedule, "Class": cls,
                        "Region": region, "StartDate": DAYS[start_i], "EndDate": DAYS[end_i],
                        "PricePerHour": price, "Autoscale": autoscale_mask is not None})
    return region


def _monthly_storage(w: World, rid, rtype, service, category, desc, gb, price, bu, env, tags,
                     start_i, end_i, region):
    months = pd.period_range(DAYS[start_i], DAYS[end_i], freq="M")
    idx, qty = [], []
    for m in months:
        ms, me = max(m.start_time, DAYS[start_i]), min(m.end_time.normalize(), DAYS[end_i])
        active = (me - ms).days + 1
        idx.append(DAYS.get_loc(m.start_time) if m.start_time >= START else 0)
        qty.append(gb * active / m.days_in_month)
    _add_rows(w, days_idx=idx, resource_id=rid, resource_type=rtype, service=service, category=category,
              desc=desc, qty=qty, unit="GB-Months", unit_price=price, bu=bu, env=env, region=region,
              tags=tags, period="month")


def generate(seed: int = 7):
    rng = np.random.default_rng(seed)
    w = World(rng=rng, cat=load_catalog())
    dem = demand_index()
    untagged = w.cat["untagged_share_rows"]  # 31.3% of rows in the real sample carry no tags
    truth_waste = []
    n_id = 0

    def rid(prefix):
        nonlocal n_id
        n_id += 1
        return f"{prefix}-{n_id:06x}"

    envs = ["prod", "staging", "dev"]
    env_p = [0.50, 0.15, 0.35]

    # ---- persistent instance fleet: starting fleet + steady launches + terminations
    starts = list(np.zeros(300, int)) + list(np.sort(rng.integers(1, N_DAYS - 20, 430)))
    for s in starts:
        life = int(rng.exponential(420))
        e = min(N_DAYS - 1, s + max(life, 20))
        bu = rng.choice([b for b in BUSINESS_UNITS if b != "ml-personalization"])
        env = rng.choice(envs, p=env_p)
        itype = _pick_types(w, 1)[0]
        cls = rng.choice(["normal", "idle", "oversized", "bursty"], p=[0.76, 0.06, 0.12, 0.06])
        tagged = rng.random() > untagged
        schedule = None
        if env != "prod":
            schedule = "always-on" if rng.random() < 0.2 else "business-hours-ok"
        r = rid("i")
        # 15% of teams deploy into another unit's account (shared sandboxes, legacy accounts)
        account = ACCOUNT_BY_BU[rng.choice(BUSINESS_UNITS)] if rng.random() < 0.15 else None
        region = _instance(w, r, itype, bu, env, s, e, cls, tagged, schedule if tagged else None, dem, f"{bu}-svc",
                           account=account)
        if cls in ("idle", "oversized"):
            truth_waste.append({"ResourceId": r, "WasteType": cls})
        if env != "prod" and schedule == "business-hours-ok":
            truth_waste.append({"ResourceId": r, "WasteType": "schedulable"})
        if itype in PREV_GEN:
            truth_waste.append({"ResourceId": r, "WasteType": "previous_generation"})
        # one EBS volume per instance; 15% of terminated instances leave it behind
        gb = float(rng.choice([30, 50, 100, 200, 500, 1000], p=[.25, .25, .2, .15, .1, .05]))
        orphan = e < N_DAYS - 1 and rng.random() < 0.15
        vend = N_DAYS - 1 if orphan else e
        vol = rid("vol")
        _monthly_storage(w, vol, "volume", "Amazon Elastic Compute Cloud", "Storage",
                         "$0.10 per GB-month of General Purpose SSD (gp2) provisioned storage",
                         gb, w.cat["storage_prices"]["ebs_gp2_gb_month"], bu, env,
                         _tags(w, bu, env, f"{bu}-svc", None, tagged), s, vend, region)
        w.inventory.append({"ResourceId": vol, "Kind": "volume", "BusinessUnit": bu, "Environment": env,
                            "Tagged": tagged, "SizeGB": gb, "AttachedTo": r,
                            "DetachedDate": DAYS[e] if orphan else pd.NaT,
                            "StartDate": DAYS[s], "EndDate": DAYS[vend], "Region": region})
        if orphan:
            truth_waste.append({"ResourceId": vol, "WasteType": "unattached_volume"})

    # ---- autoscaling web pool that follows ski-season demand
    pool = 150
    level = np.clip((dem - 0.6) / 1.4, 0, 1)
    for k in range(pool):
        mask = (k / pool) < level
        bu = BUSINESS_UNITS[k % 4]  # lift-tickets, rentals, lodging, payments
        itype = "c5.2xlarge" if k % 3 else "c5.large"
        _instance(w, rid("i"), itype, bu, "prod", 0, N_DAYS - 1, "normal", True, None, dem,
                  f"{bu}-web", autoscale_mask=mask)

    # ---- GPU fleet for personalization: steady, then an AI ramp from Jun 2026
    ai_start = DAYS.get_loc(pd.Timestamp("2026-06-01"))
    gpu_starts = [0] * 10 + list(np.sort(rng.integers(ai_start, N_DAYS - 15, 32)))
    for j, s in enumerate(gpu_starts):
        itype = _pick_types(w, 1, gpu=True)[0]
        cls = "gpu_idle" if j in (3, 17, 25) else "normal"  # notebooks left running
        r = rid("i")
        _instance(w, r, itype, "ml-personalization", "prod" if j % 4 else "dev", s, N_DAYS - 1, cls,
                  True, None, dem, "recs-engine")
        if cls == "gpu_idle":
            truth_waste.append({"ResourceId": r, "WasteType": "idle"})

    # ---- snapshots: ~3 a week; 40% have no retention policy and are never deleted
    for s in np.sort(rng.integers(0, N_DAYS - 5, 320)):
        bu = rng.choice(BUSINESS_UNITS)
        gb = float(rng.uniform(20, 800))
        keep = rng.random() < 0.4
        e = N_DAYS - 1 if keep else min(N_DAYS - 1, s + int(rng.uniform(30, 90)))
        tagged = rng.random() > untagged
        snap = rid("snap")
        extra = None if keep else {"retention": "90d"}
        region = _region(w)
        _monthly_storage(w, snap, "snapshot", "Amazon Elastic Compute Cloud", "Storage",
                         "$0.05 per GB-Month of snapshot data stored", gb,
                         w.cat["storage_prices"]["snapshot_gb_month"], bu, "prod",
                         _tags(w, bu, "prod", "backup", extra, tagged), s, e, region)
        w.inventory.append({"ResourceId": snap, "Kind": "snapshot", "BusinessUnit": bu, "Tagged": tagged,
                            "SizeGB": gb, "StartDate": DAYS[s], "EndDate": DAYS[e],
                            "Retention": None if keep else "90d", "Region": region})
        if keep and (END - DAYS[s]).days > 180:
            truth_waste.append({"ResourceId": snap, "WasteType": "old_snapshot"})

    # ---- databases (prices from the sample), networking, S3, transfer, logs
    all_days = np.arange(N_DAYS)
    for k in range(14):
        bu = BUSINESS_UNITS[k % len(BUSINESS_UNITS)]
        db = list(PRICES["rds"])[k % 4]
        p = PRICES["rds"][db]
        r = rid("db")
        _add_rows(w, days_idx=all_days, resource_id=r, resource_type="DB instance",
                  service="Amazon Relational Database Service", category="Databases",
                  desc=f"${p} per RDS {db} instance hour", qty=np.full(N_DAYS, 24.0 * (2 if k < 6 else 1)),
                  unit="Hours", unit_price=p, bu=bu, env="prod", region="us-west-2",
                  tags=_tags(w, bu, "prod", f"{bu}-db"))
    for k in range(6):
        _add_rows(w, days_idx=all_days, resource_id=rid("nat"), resource_type="NAT gateway",
                  service="Amazon Virtual Private Cloud", category="Networking",
                  desc="$0.045 per NAT Gateway Hour", qty=np.full(N_DAYS, 24.0), unit="Hours",
                  unit_price=PRICES["nat_hour"], bu="shared-network", env="prod", region="us-west-2", tags=None)
    for k in range(10):
        _add_rows(w, days_idx=all_days, resource_id=rid("alb"), resource_type="load balancer",
                  service="Elastic Load Balancing", category="Networking",
                  desc="$0.0225 per Application LoadBalancer-hour", qty=np.full(N_DAYS, 24.0), unit="Hours",
                  unit_price=PRICES["alb_hour"], bu="shared-network", env="prod", region="us-west-2", tags=None)
    month_idx = [DAYS.get_loc(m) for m in pd.date_range(START, END, freq="MS")]
    for bu in BUSINESS_UNITS:
        base_tb = 180 if bu == "data-platform" else rng.uniform(8, 40)
        gb = np.array([base_tb * 1024 * (1.025 ** i) for i in range(len(month_idx))])
        _add_rows(w, days_idx=month_idx, resource_id=f"arn:aws:s3:::summitpeak-{bu}", resource_type="bucket",
                  service="Amazon Simple Storage Service", category="Storage",
                  desc="$0.023 per GB - first 50 TB / month of storage used", qty=gb, unit="GB-Months",
                  unit_price=PRICES["s3_gb_month"], bu=bu, env="prod", region="us-west-2",
                  tags=_tags(w, bu, "prod", f"{bu}-data"), period="month")
        out_gb = dem * rng.uniform(350, 1000) * (1 + rng.normal(0, 0.05, N_DAYS))
        _add_rows(w, days_idx=all_days, resource_id=f"transfer-{bu}", resource_type="data transfer",
                  service="AWS Data Transfer", category="Networking",
                  desc="$0.090 per GB - first 10 TB / month data transfer out", qty=out_gb, unit="GB",
                  unit_price=w.cat["storage_prices"]["data_transfer_out_gb"], bu=bu, env="prod",
                  region="us-west-2", tags=_tags(w, bu, "prod", f"{bu}-svc"))
    log_gb_total = np.zeros(N_DAYS)
    for bu in BUSINESS_UNITS:
        gb = dem * rng.uniform(35, 95) * (1 + rng.normal(0, 0.06, N_DAYS))
        log_gb_total += gb
        _add_rows(w, days_idx=all_days, resource_id=f"logs-{bu}", resource_type="log group",
                  service="AmazonCloudWatch", category="Management and Governance",
                  desc="$0.50 per GB custom log data ingested in Standard log class", qty=gb, unit="GB",
                  unit_price=PRICES["logs_ingest_gb"], bu=bu, env="prod", region="us-west-2",
                  tags=_tags(w, bu, "prod", "logging"))
    _add_rows(w, days_idx=all_days, resource_id="splunk-cloud-ingest", resource_type="SaaS subscription",
              service="Splunk Cloud", category="Management and Governance",
              desc="Splunk Cloud ingest (illustrative per-GB equivalent)",
              qty=log_gb_total * ASSUME["splunk_forward_share"], unit="GB",
              unit_price=ASSUME["splunk_price_per_gb"], bu="corporate-it", env="prod", region="global",
              tags=_tags(w, "corporate-it", "prod", "security-logging"))

    bill = pd.concat(w.rows, ignore_index=True)
    bill = _apply_savings_plan(bill)
    bill.insert(0, "BillingCurrency", "USD")
    util = pd.concat(w.util, ignore_index=True)
    inv = pd.DataFrame(w.inventory)
    truth = pd.DataFrame(truth_waste)
    return bill, util, inv, truth


def _apply_savings_plan(bill: pd.DataFrame) -> pd.DataFrame:
    """Existing Compute Savings Plan bought 2025-06-01 at 35% of then-eligible spend."""
    d = ASSUME["savings_plan_discount"]
    elig = bill.ServiceName.eq("Amazon Elastic Compute Cloud") & bill.ConsumedUnit.eq("Hours")
    daily = bill[elig].groupby("ChargePeriodStart").ListCost.sum()
    sp_start = pd.Timestamp("2025-06-01")
    june = daily[(daily.index >= sp_start) & (daily.index < "2025-07-01")].mean()
    commit_hr = round(june / 24 * ASSUME["existing_sp_coverage"] * (1 - d), 2)
    covers_od = commit_hr * 24 / (1 - d)   # on-demand dollars covered per day
    frac = (np.minimum(daily, covers_od) / daily).where(daily.index >= sp_start, 0.0)
    bill["CommitmentDiscountType"] = None
    bill["PricingCategory"] = "Standard"
    f = bill.loc[elig, "ChargePeriodStart"].map(frac).fillna(0)
    bill["EffectiveCost"] = bill.ListCost
    bill.loc[elig, "EffectiveCost"] = bill.loc[elig, "ListCost"] * (1 - d * f)
    bill.loc[elig & (f > 0), "CommitmentDiscountType"] = "Savings Plan"
    bill.loc[elig & (f > 0), "PricingCategory"] = "Committed"
    unused = (covers_od - daily).clip(lower=0) * (1 - d)
    unused = unused[(unused.index >= sp_start) & (unused > 0)]
    if len(unused):
        extra = pd.DataFrame({"ChargePeriodStart": unused.index, "ChargePeriodEnd": unused.index + pd.Timedelta(days=1),
                              "BillingPeriodStart": unused.index.to_period("M").to_timestamp(),
                              "ProviderName": "AWS", "ChargeCategory": "Usage",
                              "ServiceName": "Savings Plans for AWS Compute usage", "ServiceCategory": "Compute",
                              "ResourceId": "sp-compute-1yr", "ResourceType": "savings plan",
                              "ChargeDescription": "Unused Savings Plan commitment", "ConsumedQuantity": 0.0,
                              "ConsumedUnit": "Hours", "ListUnitPrice": 0.0, "ListCost": 0.0,
                              "EffectiveCost": unused.values, "SubAccountId": "199999999999",
                              "RegionId": "global", "Tags": None, "_env": "prod", "_bu_truth": "shared-network",
                              "CommitmentDiscountType": "Savings Plan", "PricingCategory": "Committed"})
        bill = pd.concat([bill, extra], ignore_index=True)
    bill["BilledCost"] = bill.EffectiveCost
    bill["CommitmentDiscountId"] = np.where(bill.CommitmentDiscountType.notna(), "sp-compute-1yr", None)
    bill.attrs["savings_plan_commit_per_hour"] = commit_hr
    return bill


def write_outputs(seed: int = 7):
    OUT.mkdir(exist_ok=True)
    bill, util, inv, truth = generate(seed)
    focus_cols = [c for c in bill.columns if not c.startswith("_")]
    bill[focus_cols].to_csv(OUT / "focus_billing.csv.gz", index=False)
    bill.to_parquet(OUT / "focus_billing.parquet", index=False)
    util.to_csv(OUT / "utilization.csv.gz", index=False)
    inv.to_csv(OUT / "inventory.csv", index=False)
    # the version a real FinOps team would have: no planted "Class" label
    inv.drop(columns=["Class"]).to_csv(OUT / "inventory_public.csv", index=False)
    truth.to_csv(OUT / "waste_truth.csv", index=False)
    pd.Series(ACCOUNTS, name="BusinessUnit").rename_axis("SubAccountId").to_csv(OUT / "account_map.csv")
    meta = {"rows": len(bill), "start": str(START.date()), "end": str(END.date()),
            "savings_plan_commit_per_hour": bill.attrs["savings_plan_commit_per_hour"], "assumptions": ASSUME}
    (OUT / "generation.json").write_text(json.dumps(meta, indent=2))
    return bill, util, inv, truth


if __name__ == "__main__":
    b, u, i, t = write_outputs()
    m = b.groupby(b.BillingPeriodStart.dt.to_period("M")).agg(list_=("ListCost", "sum"), eff=("EffectiveCost", "sum"))
    print(f"{len(b):,} billing rows, {len(u):,} utilization rows, {len(i)} resources")
    print(m.round(0).to_string())
    print(t.WasteType.value_counts().to_dict())
