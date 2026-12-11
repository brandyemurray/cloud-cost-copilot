"""Chargeback: who owns every dollar.

Order of rules (FinOps "Inform" phase):
  1. business_unit tag on the resource
  2. no tag -> the account's owner (account map)
  3. shared costs (shared-network account, unused commitment) -> split by each unit's direct cost
"""
import json

import pandas as pd

from . import data


def allocate(month: str | None = None) -> dict:
    b = data.bill()
    if month:
        b = b[b.Month == pd.Period(month, "M")]
    tag_bu = b.Tags.map(lambda t: json.loads(t).get("business_unit") if isinstance(t, str) else None)
    acct_bu = b.SubAccountId.astype(str).map(data.account_map())
    owner = tag_bu.fillna(acct_bu)
    method = pd.Series("tag", index=b.index).where(tag_bu.notna(), "account")
    shared = owner.eq("shared-network") | owner.isna()
    method[shared] = "shared split"

    cost = b.EffectiveCost
    direct = cost[~shared].groupby(owner[~shared]).sum()
    shared_total = cost[shared].sum()
    allocated = direct + shared_total * direct / direct.sum()

    # Ground truth exists only because the data is synthetic: grade the account fallback.
    untagged_direct = (~shared) & tag_bu.isna()
    acc_ok = (owner[untagged_direct] == b.loc[untagged_direct, "_bu_truth"])
    acc_accuracy = float(cost[untagged_direct][acc_ok].sum() / cost[untagged_direct].sum()) if untagged_direct.any() else 1.0

    total = float(cost.sum())
    return {
        "month": month or "all",
        "total_cost": round(total, 2),
        "share_by_method": {k: round(float(v / total), 4) for k, v in cost.groupby(method).sum().items()},
        "account_fallback_accuracy": round(acc_accuracy, 4),
        "allocated_by_unit": {k: round(float(v), 2) for k, v in allocated.sort_values(ascending=False).items()},
    }


if __name__ == "__main__":
    print(json.dumps(allocate("2026-11"), indent=2))
