"""Waste finder (FinOps "Optimize" phase).

Each rule is deterministic, reads only billing + inventory + utilization, and returns
findings with the evidence behind them. Savings are monthly, based on the last 30 days.
Rules never act; they recommend. A person (the resource owner) decides.
"""
import json

import numpy as np
import pandas as pd

from . import data
from .generate import PREV_GEN

WINDOW_DAYS = 30
SCHEDULE_SAVINGS = 1 - (12 * 5) / (24 * 7)   # run 12h x 5 days instead of 24x7 -> 64%
RULES = {
    "W01": "Idle instance: p95 CPU under 5% every day for the last 14 days",
    "W02": "Oversized instance: p95 CPU under 30% and p95 memory under 40% over 30 days -> one size down",
    "W03": "Unattached volume: still billed after its instance was terminated",
    "W04": "Old snapshot: older than 180 days with no retention tag",
    "W05": "Non-prod instance running 24x7 that is allowed to sleep nights and weekends",
    "W06": "Previous-generation instance with a cheaper current-generation equivalent",
}


def _last_window(df, col):
    start = data.AS_OF - pd.Timedelta(days=WINDOW_DAYS - 1)
    return df[df[col] >= start]


def find_waste() -> pd.DataFrame:
    b, u, inv = data.bill(), data.util(), data.inventory()
    recent_cost = (_last_window(b[b.ConsumedUnit == "Hours"], "ChargePeriodStart")
                   .groupby("ResourceId").EffectiveCost.sum() * 30.4 / WINDOW_DAYS)
    last_month = b[b.Month == data.AS_OF.to_period("M")].groupby("ResourceId").EffectiveCost.sum()
    tags = b.drop_duplicates("ResourceId").set_index("ResourceId").Tags.map(
        lambda t: json.loads(t) if isinstance(t, str) else {})
    out = []

    def add(rule, rid, saving, evidence, action):
        tg = tags.get(rid, {})
        out.append({"FindingId": f"{rule}-{rid}", "Rule": rule, "ResourceId": rid,
                    "BusinessUnit": tg.get("business_unit"), "Environment": tg.get("environment"),
                    "MonthlySavings": round(float(saving), 2), "Evidence": evidence, "Action": action})

    # --- instances with utilization
    uw = _last_window(u, "UsageDate")
    stats = uw.groupby("ResourceId").agg(days=("CpuP95", "size"), cpu95=("CpuP95", lambda s: np.percentile(s, 95)),
                                         mem95=("MemP95", lambda s: np.percentile(s, 95)))
    last14 = u[u.UsageDate > data.AS_OF - pd.Timedelta(days=14)].groupby("ResourceId").agg(
        d14=("CpuP95", "size"), max14=("CpuP95", "max"))
    stats = stats.join(last14, how="left")
    inst = inv[inv.Kind == "instance"].set_index("ResourceId")
    for rid, s in stats.iterrows():
        cost = recent_cost.get(rid, 0.0)
        if cost <= 0 or s.days < 14:
            continue
        itype = inst.at[rid, "InstanceType"]
        if s.d14 == 14 and s.max14 < 5:
            add("W01", rid, cost, f"{itype}: max daily p95 CPU {s.max14:.1f}% over 14 days; ${cost:,.0f}/month",
                "Stop after owner confirms; snapshot first")
            continue
        if s.cpu95 < 30 and s.mem95 < 40 and not bool(inst.at[rid, "Autoscale"]):
            add("W02", rid, cost * 0.5, f"{itype}: 30-day p95 CPU {s.cpu95:.0f}%, memory {s.mem95:.0f}%",
                "Downsize one size in the same family")
        tg = tags.get(rid, {})
        if tg.get("environment") in ("dev", "staging") and tg.get("schedule") != "always-on":
            add("W05", rid, cost * SCHEDULE_SAVINGS, f"{tg['environment']} {itype} ran 24 h/day for {int(s.days)} days",
                "Schedule off nights and weekends (12h x 5d)")
        if itype in PREV_GEN:
            new = PREV_GEN[itype]
            p_old = inst.at[rid, "PricePerHour"]
            from .catalog import load_catalog
            p_new = load_catalog()["instances"][new]["price_per_hour"]
            add("W06", rid, cost * (1 - p_new / p_old), f"{itype} ${p_old}/h -> {new} ${p_new}/h",
                f"Move to {new}")

    # --- storage
    vols = inv[(inv.Kind == "volume") & inv.DetachedDate.notna()]
    for _, v in vols.iterrows():
        if v.ResourceId in last_month.index:
            add("W03", v.ResourceId, last_month[v.ResourceId],
                f"{v.SizeGB:.0f} GB gp2, detached since {v.DetachedDate.date()}", "Snapshot, then delete")
    snaps = inv[inv.Kind == "snapshot"]
    for _, s in snaps.iterrows():
        age = (data.AS_OF - s.StartDate).days
        has_retention = "retention" in tags.get(s.ResourceId, {})
        if s.ResourceId in last_month.index and age > 180 and not has_retention:
            add("W04", s.ResourceId, last_month[s.ResourceId], f"{s.SizeGB:.0f} GB, {age} days old, no retention tag",
                "Confirm with owner, then delete")
    return pd.DataFrame(out)


def dedupe_savings(f: pd.DataFrame) -> float:
    """Several rules can hit one resource; savings compound, they don't add."""
    total = 0.0
    for rid, g in f.groupby("ResourceId"):
        base = recent = g.MonthlySavings.max()
        if len(g) > 1:
            # convert each to a fraction of the resource's cost and combine 1 - prod(1 - f)
            cost = data.bill().pipe(lambda b: b[(b.ResourceId == rid) &
                                                (b.ChargePeriodStart > data.AS_OF - pd.Timedelta(days=30))]).EffectiveCost.sum() * 30.4 / 30
            if cost > 0:
                fr = np.clip(g.MonthlySavings / cost, 0, 1)
                recent = cost * (1 - np.prod(1 - fr))
        total += recent if len(g) > 1 else base
    return round(total, 2)


TRUTH_MAP = {"idle": "W01", "oversized": "W02", "unattached_volume": "W03",
             "old_snapshot": "W04", "schedulable": "W05", "previous_generation": "W06"}


def grade(f: pd.DataFrame) -> dict:
    """Precision and recall against the planted waste (possible only with synthetic data)."""
    t = data.truth().copy()
    t["Rule"] = t.WasteType.map(TRUTH_MAP)
    active = set(data.bill()[data.bill().ChargePeriodStart > data.AS_OF - pd.Timedelta(days=30)].ResourceId)
    t = t[t.ResourceId.isin(active)]
    res = {}
    for rule in RULES:
        found = set(f.loc[f.Rule == rule, "ResourceId"])
        real = set(t.loc[t.Rule == rule, "ResourceId"])
        tp = len(found & real)
        res[rule] = {"found": len(found), "planted_active": len(real), "true_positives": tp,
                     "precision": round(tp / len(found), 3) if found else None,
                     "recall": round(tp / len(real), 3) if real else None}
    return res


if __name__ == "__main__":
    f = find_waste()
    print(f.groupby("Rule").agg(n=("FindingId", "size"), savings=("MonthlySavings", "sum")).round(0))
    print("deduped monthly savings", dedupe_savings(f))
    print(json.dumps(grade(f), indent=1))
