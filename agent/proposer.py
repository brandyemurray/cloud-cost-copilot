"""A deterministic agent run: read findings through the tools, file one proposal per business unit.

This is the path that runs without an API key. An MCP client such as Claude Desktop can call the
same tools; whatever drafts the proposal, the validator and the human queue are the same.
"""
import pandas as pd

from . import queue, tools

RULE_WORDS = {"W01": "idle instances", "W02": "oversized instances", "W03": "unattached volumes",
              "W04": "old snapshots", "W05": "non-prod schedules", "W06": "previous-generation types"}


def run(top_units: int = 4) -> list[dict]:
    f = pd.DataFrame(tools.list_findings(limit=10_000))
    f = f[f.BusinessUnit.notna()]
    # one saving per resource: keep each resource's largest finding
    f = f.sort_values("MonthlySavings", ascending=False).drop_duplicates("ResourceId")
    units = f.groupby("BusinessUnit").MonthlySavings.sum().sort_values(ascending=False).head(top_units)
    results = []
    for bu, total in units.items():
        g = f[f.BusinessUnit == bu]
        mix = g.groupby("Rule").MonthlySavings.sum().sort_values(ascending=False)
        parts = ", ".join(f"{RULE_WORDS[r]} ${v:,.0f}" for r, v in mix.items())
        top = g.iloc[0]
        rationale = (f"{len(g)} findings for {bu}: {parts}. Largest single item: {top.ResourceId} "
                     f"({top.Evidence}). Recommend the owner review each item before any change.")
        results.append(tools.submit_proposal(f"Savings review for {bu}", g.FindingId.tolist(),
                                             round(float(g.MonthlySavings.sum()), 2), rationale))
    return results


if __name__ == "__main__":
    queue.reset()
    for r in run():
        print(r)
    print(queue.list_all())
