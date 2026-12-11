"""Read-only tools the savings agent can call, plus one tool that files a proposal.

Least privilege: there is no tool that approves, stops, deletes or buys anything.
Every number the agent can see comes from the deterministic analyses in copilot/.
"""
import json
from pathlib import Path

import pandas as pd

from . import queue, validator

OUT = Path(__file__).resolve().parents[1] / "out"


def _results():
    return json.loads((OUT / "results.json").read_text())


def _findings() -> pd.DataFrame:
    return pd.read_csv(OUT / "findings.csv")


def get_spend_summary() -> dict:
    """Last month's total spend, chargeback by business unit, and how each dollar was assigned."""
    r = _results()
    a = r["allocation_last_month"]
    return {"as_of": r["as_of"], "month": a["month"], "total_cost": a["total_cost"],
            "assigned_by": a["share_by_method"], "by_business_unit": a["allocated_by_unit"]}


def list_findings(rule: str | None = None, business_unit: str | None = None,
                  min_monthly_savings: float = 0.0, limit: int = 50) -> list[dict]:
    """Waste findings with evidence. Filter by rule (W01-W06), business unit, or minimum savings."""
    f = _findings()
    if rule:
        f = f[f.Rule == rule]
    if business_unit:
        f = f[f.BusinessUnit == business_unit]
    f = f[f.MonthlySavings >= min_monthly_savings].sort_values("MonthlySavings", ascending=False)
    return f.head(limit)[["FindingId", "Rule", "ResourceId", "BusinessUnit", "Environment",
                          "MonthlySavings", "Evidence", "Action"]].to_dict("records")


def get_evidence(finding_id: str) -> dict:
    """Full evidence for one finding: the rule, the measurements, the cost behind the saving."""
    f = _findings()
    row = f[f.FindingId == finding_id]
    if row.empty:
        return {"error": f"unknown finding {finding_id}"}
    from copilot.waste import RULES
    rec = row.iloc[0].to_dict()
    rec["RuleText"] = RULES[rec["Rule"]]
    return rec


def get_commitment_options() -> dict:
    """Savings Plan options: recommended (sized after cleanup) vs sized before cleanup, by scenario."""
    c = _results()["commitments"]
    return {k: c[k] for k in ("assumed_discount", "existing_commit_per_hour", "recommended_commit_per_hour",
                              "additional_to_buy_per_hour", "recommended", "sized_before_cleanup_per_hour",
                              "sized_before_cleanup")}


def submit_proposal(title: str, finding_ids: list[str], claimed_monthly_savings: float, rationale: str) -> dict:
    """File a savings proposal for a person to review. It is checked, then queued as PENDING.
    This tool cannot approve or carry out anything."""
    check = validator.validate(finding_ids, claimed_monthly_savings, rationale, _findings())
    if not check["ok"]:
        return {"status": "REJECTED_BY_VALIDATOR", "reasons": check["reasons"]}
    pid = queue.add(title, finding_ids, claimed_monthly_savings, rationale, check["needs_owner_review"])
    return {"status": "PENDING", "proposal_id": pid, "needs_owner_review": check["needs_owner_review"],
            "note": "A person must approve this in the review queue."}


TOOLS = [get_spend_summary, list_findings, get_evidence, get_commitment_options, submit_proposal]
