---
title: "Cloud Cost & Capacity: Commit After You Clean Up"
kind: build
week: 4
domain: FinOps & Capacity Planning
summary: "Forecasting cloud spend with an AI line of its own, sizing Savings Plans against the low case, and an agent that proposes savings a person approves."
---

**The short version:** I built a FinOps toolkit on the FinOps Foundation's FOCUS billing format. It found $37.5K a month in waste (about 18% of the bill), forecast the next year within a P10 to P90 range, and recommended a Savings Plan level that saves $349K a year and stays fully used even if demand drops. An AI agent turns findings into proposals, and a person approves every one.

## The company

Summit Peak Resorts is fictional: a ski-resort company (the same one from my observability lab) with eight business units, a winter peak, and a new AI personalization program. Its billing is in FOCUS 1.0 format. The instance types, prices, regions, tag structure and the share of untagged resources (31.3%) come from the [FinOps Foundation's anonymized real billing sample](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data). The company, its growth and its waste are synthetic, and the waste is planted so every rule can be graded.

## 1. Who owns every dollar

Tags explained 86.5% of November's $202K. For the rest, I fell back to the account owner, which sounds safe but was right only 91.5% of the time, because 15% of teams deploy into another unit's account. Shared networking is split by each unit's direct spend.

**Lesson:** the account map is a patch, not a plan. Tag coverage is the first FinOps metric to report.

## 2. Waste, with evidence

Six rules, each with the evidence behind it:

| Rule | $/month | Precision | Recall |
|---|---|---|---|
| Non-prod running 24x7 | $27,118 | 88% | 74% |
| Idle instances (3 are GPU notebooks left on: $3.3K) | $4,484 | 100% | 100% |
| Oversized instances | $3,551 | 100% | 96% |
| Old snapshots, no retention tag | $2,012 | 100% | 100% |
| Unattached volumes | $1,218 | 100% | 100% |
| Previous-generation types | $44 | 100% | 82% |

The biggest rule is also the least certain, and that's the interesting part. Its false positives are dev GPU machines that run training jobs overnight, so "turn it off at night" is wrong for them. Most of its misses (23 of 28) are machines with no tags: nobody can tell they're non-prod. A rule can find the money. Only the owner knows whether the machine is needed.

## 3. A forecast that knows AI is different

GPU spend went from $10K in May to $42.7K in November 2026. It doesn't follow ski season. A single seasonal model on the whole bill missed by 11.2% a month after the ramp, worse than just repeating last month (8.6%). Forecasting AI as its own line, next to a seasonal model for everything else, cut the miss to 5.9%.

Next 12 months: **$2.73M expected, $2.42M to $3.27M** (P10 to P90). The AI line assumes six more months of growth, then a steady state, with a ±30% band because it has no history to learn from.

This is the same idea as the AI spend line in the Montana biennium forecast I built: new demand with no history gets its own driver and its own uncertainty.

## 4. How much to commit

A Savings Plan is a promise to spend a set amount per hour for a year in exchange for a discount (28% assumed here). Commit too little and you pay on-demand prices. Commit too much and you pay for capacity nobody uses.

I wrote the rule before looking at results: **commit no more than the lowest day of the low-demand (P10) forecast, after planned cleanup.**

| Option | $/hour | Low demand | Expected | High demand |
|---|---|---|---|---|
| Recommended: sized after cleanup | $102.56 | $349K saved, 100% used | $349K | $349K |
| Sized on today's bill, before cleanup | $137.52 | $138K saved, **$238K unused** | $455K | $468K |

Committing before cleanup looks better on the expected line. But cleanup removes about $50 an hour of on-demand compute, so that commitment is sized for machines you're about to turn off. In the low case, it throws away $238K.

**Lesson:** clean up first, then commit. And show leaders the low line, not just the expected one.

## 5. Logs: what needs Splunk, and what just needs storage

At the State of Montana, I planned moving log storage from Splunk to Snowflake, because most logs only need to be kept and occasionally searched. Here, keeping 25% of the volume in Splunk for real-time security alerts and storing the rest in Snowflake nets $14K to $49K a year, depending on the Splunk price. The prices are illustrative assumptions; the decision structure is the point.

## 6. An agent that proposes, and a person who decides

An MCP server gives an AI agent five tools: four that read and one that files a proposal. There's no tool to approve, stop, delete or buy. Every proposal passes a validator:

- It cites real findings.
- It claims no more than the evidence supports.
- It explains the evidence.
- It recommends rather than orders: "terminate now" is rejected.
- It keeps account numbers out of the text.

Then a named person approves it in the review queue. The first run filed four proposals, led by personalization at $10.6K a month.

## What's honest about it

- The company is synthetic. The prices and tag patterns are real.
- The discount, the Splunk price and the Snowflake prices are labeled assumptions.
- The Snowflake SQL mirrors the Python rules but hasn't been run end to end yet.
- 18 tests cover cost reconciliation, rule precision, the commitment math, the validator, and the fact that the agent has no approve tool.

[Code on GitHub](https://github.com/brandyemurray/cloud-cost-copilot)
