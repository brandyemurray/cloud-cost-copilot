# Cloud Cost & Capacity Copilot

**Forecast cloud spend, size commitments safely, find waste, and let an AI agent propose savings that a person approves.** Built on the FinOps Foundation's FOCUS billing format, with real instance types and prices from the Foundation's anonymized sample data.

![Forecast](docs/images/forecast.png)

## What it found (Summit Peak Resorts, a fictional ski-resort company, Dec 2024 to Nov 2026)

| Question | Answer |
|---|---|
| How much was spent? | $4.12M over 24 months; $202K in November 2026 |
| Who owns it? | Tags explain 86.5% of November dollars. The account owner covers another 13.3%, and that fallback is right only 91.5% of the time, because 15% of teams deploy into someone else's account. |
| How much is waste? | **$37.5K a month** (about 18% of the bill), across 322 findings |
| Biggest single lesson | Non-prod machines running 24x7: $27.1K a month. The rule misses 28 of them, and **23 of those carry no tags**. |
| What will we spend? | Next 12 months: P50 $2.73M, P10 $2.42M, P90 $3.27M |
| Why the forecast splits out AI | GPU spend went from $10K in May to $42.7K in November 2026. One seasonal model on the whole bill missed by 11.2% a month after the ramp, worse than a naive guess (8.6%). Forecasting AI as its own driver: 5.9%. |
| How much to commit? | Hold **$102.56/hour** in Compute Savings Plans ($66.78/hour more than today): **$349K a year saved, fully used even in the low-demand case** |
| What if we commit before cleanup? | $137.52/hour earns more if demand holds ($455K), but in the low case it saves only $138K and leaves **$238K of commitment unused** |
| Splunk logs to Snowflake? | Moving 75% of Splunk log volume (about 100,000 GB a year) to Snowflake storage nets **$14K to $49K a year**, depending on the Splunk price (illustrative assumptions) |

![Commitment](docs/images/commitment.png)

## How it works

```
FOCUS sample (real, CC BY 4.0) ──> catalog: instance types, prices, regions, tag shape, 31% untagged
                                        │
synthetic company (24 months) ──> FOCUS billing + utilization + inventory (+ planted waste, graded)
                                        │
        ┌──────────────┬────────────────┼─────────────────┬──────────────────┐
   chargeback      waste rules      forecast          commitments          log scenario
  (tag > account  (W01-W06, with   (backtested,      (P10 trough after    (Splunk vs
   > shared)       evidence)        P10/P50/P90)      cleanup)             Snowflake)
        └──────────────┴────────────────┼─────────────────┴──────────────────┘
                                        │
                 MCP server: 4 read-only tools + submit_proposal
                                        │
                 validator (V1-V5) ──> review queue ──> a named person approves
```

### FinOps lifecycle mapping
- **Inform:** FOCUS billing, chargeback with tag coverage, forecast with prediction intervals
- **Optimize:** six waste rules, commitment planning against forecast risk, log storage tiering
- **Operate:** an agent that proposes, a validator that checks, a person who decides

## Waste rules and how well they work

The waste is planted, so each rule can be graded. Precision = how many findings were real waste. Recall = how much of the real waste was found.

| Rule | What it catches | Findings | $/month | Precision | Recall |
|---|---|---|---|---|---|
| W01 | Idle: p95 CPU under 5% for 14 days (includes 3 GPU notebooks left running, $3.3K) | 12 | $4,484 | 100% | 100% |
| W02 | Oversized: p95 CPU under 30% and memory under 40% for 30 days | 25 | $3,551 | 100% | 96% |
| W03 | Volumes still billed after their instance was terminated | 71 | $1,218 | 100% | 100% |
| W04 | Snapshots older than 180 days with no retention tag | 108 | $2,012 | 100% | 100% |
| W05 | Non-prod running 24x7 that may sleep nights and weekends | 92 | $27,118 | 88% | 74% |
| W06 | Previous-generation types with a cheaper current type | 14 | $44 | 100% | 82% |

Totals are de-duplicated: a resource hit by two rules is counted once ($37,512/month, not the $38,427 sum).

**The misses are the lesson.** W05's 11 false positives are dev GPU boxes in personalization that run training jobs overnight; a person who knows the team would say "no." Most of its misses (23 of 28) are untagged machines: nobody can tell they're non-prod. Most of the rest are idle, so they're flagged to stop instead. That's why the agent never acts: it files proposals, and owners decide.

## The agent: least privilege, evidence, a person approves

`agent/mcp_server.py` exposes five tools to any MCP client (Claude Desktop, for example):

| Tool | Does |
|---|---|
| `get_spend_summary` | Last month's spend and chargeback |
| `list_findings` | Waste findings with evidence, filterable |
| `get_evidence` | Full evidence for one finding |
| `get_commitment_options` | Recommended vs. before-cleanup commitment, by scenario |
| `submit_proposal` | Files a proposal as PENDING |

There is no tool that approves, stops, deletes or buys. Every proposal goes through `agent/validator.py`:

- **V1** cites real finding ids
- **V2** claims no more savings than the cited evidence supports
- **V3** explains the evidence
- **V4** recommends, never orders ("terminate now" is rejected)
- **V5** keeps account numbers out of the text

Then `python -m agent.approve approve <id> --by "<name>"` records who decided. The deterministic run (`python -m agent.proposer`) filed four proposals, led by ml-personalization at $10.6K/month.

## Run it

```bash
pip install -r requirements.txt
make all        # catalog -> generate -> report -> agent -> tests (about 30 seconds)
```

Snowflake (same results in SQL, plus Snowflake ML FORECAST): run `snowflake/01_setup.sql` to `04_forecast.sql` in order; upload four files from `out/` after step 1.

## What's real, what's synthetic, what's assumed

- **Real:** instance types, on-demand prices, region mix, tag structure and the 31.3% untagged share come from the [FinOps Foundation FOCUS sample data](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data) (anonymized real billing, CC BY 4.0). Unit prices for S3, EBS, snapshots, CloudWatch Logs ingest, NAT gateways, load balancers and RDS are read from its SKU descriptions.
- **Synthetic:** the company, fleet, growth, ski-season demand, AI ramp, utilization and planted waste.
- **Assumed** (in one place, `copilot/generate.py` and `copilot/logs.py`): a 28% Savings Plan discount, the Splunk per-GB price, Snowflake storage and credit prices. These are illustrative, not vendor quotes.
- **Simplifications:** storage is billed monthly and compute daily; hourly commitment math uses daily averages with a per-month low-day factor.
- **Honest gaps:** the Snowflake SQL is written to mirror the Python rules but has not yet been run end to end; APPROX_PERCENTILE can shift a borderline W02 finding. The agent's drafting step is deterministic; any MCP client can drive the same tools.

## Repo map

```
copilot/   catalog, generate, allocate, waste, forecast, commitments, logs, report
agent/     tools, validator, queue, mcp_server, proposer, approve
snowflake/ 01_setup, 02_load, 03_views, 04_forecast
tests/     18 tests
docs/      images, case study, LinkedIn draft
```

Data attribution: FOCUS-Sample-Data by the FinOps Foundation, licensed under CC BY 4.0.
