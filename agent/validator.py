"""Checks every proposal before it reaches a person. The agent can't argue past these."""
import re

import pandas as pd

ACTION_WORDS = re.compile(r"\b(terminate|delete|stop|purchase|buy)\w*\s+(now|immediately|today)\b", re.I)
ID_LIKE = re.compile(r"\b\d{12}\b")   # AWS account numbers don't belong in proposal text


def validate(finding_ids, claimed, rationale, findings: pd.DataFrame) -> dict:
    reasons = []
    ids = list(dict.fromkeys(finding_ids or []))
    known = findings.set_index("FindingId")
    missing = [i for i in ids if i not in known.index]
    if not ids:
        reasons.append("V1: a proposal must cite at least one finding")
    if missing:
        reasons.append(f"V1: unknown finding ids {missing[:5]}")
    cited = known.loc[[i for i in ids if i in known.index]]
    # per resource, the largest single saving: rules on one resource don't add up
    supported = float(cited.groupby("ResourceId").MonthlySavings.max().sum()) if len(cited) else 0.0
    if claimed is None or claimed <= 0:
        reasons.append("V2: claimed savings must be positive")
    elif claimed > supported * 1.01 + 0.01:
        reasons.append(f"V2: claims ${claimed:,.2f}/month but cited evidence supports ${supported:,.2f}")
    if not rationale or len(rationale.strip()) < 20:
        reasons.append("V3: rationale must explain the evidence")
    elif ACTION_WORDS.search(rationale):
        reasons.append("V4: proposals recommend; they don't order immediate actions")
    if rationale and ID_LIKE.search(rationale):
        reasons.append("V5: remove account numbers from the rationale")
    needs_owner = bool(len(cited)) and bool((cited.Environment.fillna("unknown") != "dev").any())
    return {"ok": not reasons, "reasons": reasons, "supported_monthly_savings": round(supported, 2),
            "needs_owner_review": needs_owner}
