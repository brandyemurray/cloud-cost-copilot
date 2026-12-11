import asyncio
import json
import os
import tempfile

os.environ.setdefault("COPILOT_QUEUE_DB", os.path.join(tempfile.mkdtemp(), "test_queue.db"))

import numpy as np
import pandas as pd
import pytest

from copilot import allocate, commitments, data, forecast, logs, waste
from copilot.generate import ASSUME, PREV_GEN
from agent import queue, tools, validator

FOCUS_REQUIRED = ["BilledCost", "EffectiveCost", "ListCost", "ChargePeriodStart", "ChargePeriodEnd",
                  "BillingPeriodStart", "ProviderName", "ServiceName", "ServiceCategory", "ResourceId",
                  "ChargeCategory", "ConsumedQuantity", "ConsumedUnit", "ListUnitPrice", "SubAccountId",
                  "RegionId", "Tags", "PricingCategory", "CommitmentDiscountType", "BillingCurrency"]


# ---------- data ----------
def test_focus_columns_present():
    cols = pd.read_csv(data.OUT / "focus_billing.csv.gz", nrows=5).columns
    assert set(FOCUS_REQUIRED) <= set(cols)
    assert not any(c.startswith("_") for c in cols), "ground-truth columns must not ship in the FOCUS file"


def test_costs_reconcile():
    b = data.bill()
    assert (b.ListCost >= 0).all()
    usage = b[b.ResourceType != "savings plan"]
    assert (usage.EffectiveCost <= usage.ListCost + 1e-9).all()
    assert np.allclose(b.BilledCost, b.EffectiveCost)


def test_savings_plan_only_after_purchase():
    b = data.bill()
    before = b[(b.ChargePeriodStart < "2025-06-01") & (b.PricingCategory == "Committed")]
    assert before.empty


def test_untagged_share_comes_from_real_sample():
    cat = json.loads((data.OUT.parent / "data" / "catalog.json").read_text())
    assert 0.30 < cat["untagged_share_rows"] < 0.33


# ---------- allocation ----------
def test_every_dollar_allocated():
    a = allocate.allocate("2026-11")
    assert abs(sum(a["allocated_by_unit"].values()) - a["total_cost"]) < 1.0
    assert abs(sum(a["share_by_method"].values()) - 1) < 1e-3  # shares are rounded to 4 places


# ---------- waste ----------
@pytest.fixture(scope="module")
def findings():
    return waste.find_waste()


def test_waste_precision(findings):
    g = waste.grade(findings)
    for rule in ("W01", "W02", "W03", "W04", "W06"):
        assert g[rule]["precision"] >= 0.9, rule


def test_bursty_instances_not_called_oversized(findings):
    inv = data.inventory()
    bursty = set(inv[inv.Class == "bursty"].ResourceId)
    flagged = set(findings[findings.Rule == "W02"].ResourceId)
    assert len(bursty & flagged) <= 1


def test_untagged_instances_never_scheduled(findings):
    inv = data.inventory().set_index("ResourceId")
    w05 = findings[findings.Rule == "W05"].ResourceId
    assert inv.loc[w05, "Tagged"].all()


def test_previous_gen_saving_uses_cheaper_type(findings):
    assert (findings[findings.Rule == "W06"].MonthlySavings > 0).all()
    assert all(k.startswith("t2.") for k in PREV_GEN)


def test_dedupe_never_exceeds_sum(findings):
    assert waste.dedupe_savings(findings) <= findings.MonthlySavings.sum() + 0.01


# ---------- forecast ----------
def test_ai_driver_beats_single_seasonal_model_since_ramp():
    r = forecast.run()
    m = r["backtest_mape_since_jun_2026"]
    assert m["seasonal_plus_ai_driver"] < m["seasonal_total"]


def test_interval_contains_p50():
    for row in forecast.run()["forecast"]:
        assert row["p10"] <= row["p50"] <= row["p90"]


# ---------- commitments ----------
def test_annual_cost_math():
    d = ASSUME["savings_plan_discount"]
    od = np.array([100.0]); days = np.array([30])
    cost0, _ = commitments.annual_cost(0, od, days)
    assert cost0 == pytest.approx(100 * 720)
    full = 100 * (1 - d)
    cost, util = commitments.annual_cost(full, od, days)
    assert cost == pytest.approx(full * 720) and util == pytest.approx(1.0)
    cost2, util2 = commitments.annual_cost(full * 2, od, days)
    assert util2 == pytest.approx(0.5) and cost2 > cost


def test_recommended_commitment_is_fully_used_in_low_case():
    p = commitments.plan()
    assert p["recommended"]["p10"]["utilization"] >= 0.99
    assert p["sized_before_cleanup_per_hour"] > p["recommended_commit_per_hour"]


# ---------- logs ----------
def test_log_scenario_savings_grow_with_price():
    s = [r["net_annual_savings"] for r in logs.scenario()["sensitivity"]]
    assert s == sorted(s)


# ---------- agent ----------
def test_validator_rules(findings):
    f = pd.read_csv(data.OUT / "findings.csv")
    one = f.iloc[0]
    ok = validator.validate([one.FindingId], one.MonthlySavings, "Idle for fourteen days with evidence attached.", f)
    assert ok["ok"]
    assert not validator.validate([], 10, "x" * 30, f)["ok"]
    assert not validator.validate([one.FindingId], one.MonthlySavings * 2, "x" * 30, f)["ok"]
    assert not validator.validate([one.FindingId], one.MonthlySavings, "Delete now, nobody uses it.", f)["ok"]
    assert not validator.validate([one.FindingId], one.MonthlySavings, "Account 100000000000 is idle a lot.", f)["ok"]


def test_queue_requires_named_person():
    queue.reset()
    pid = queue.add("t", ["x"], 1.0, "r", True)
    with pytest.raises(ValueError):
        queue.decide(pid, "APPROVED", "")
    queue.decide(pid, "APPROVED", "Brandy")
    with pytest.raises(ValueError):
        queue.decide(pid, "REJECTED", "Brandy")   # already decided
    queue.reset()


def test_mcp_server_has_no_approve_or_act_tool():
    from agent.mcp_server import server
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"get_spend_summary", "list_findings", "get_evidence", "get_commitment_options", "submit_proposal"}
    assert not any(w in n for n in names for w in ("approve", "delete", "stop", "buy", "terminate"))
