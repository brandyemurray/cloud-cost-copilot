-- 03_views.sql: chargeback, tag coverage, waste rules and commitment coverage in SQL.
-- The waste rules use the same thresholds as copilot/waste.py, so results should match.
USE WAREHOUSE FINOPS_WH;
USE DATABASE FINOPS;

-- Typed billing with tags parsed from JSON into a VARIANT
CREATE OR REPLACE VIEW CORE.BILLING AS
SELECT b.*,
       TRY_PARSE_JSON(b.Tags)                       AS tag_json,
       tag_json:business_unit::STRING               AS tag_business_unit,
       tag_json:environment::STRING                 AS tag_environment,
       tag_json:schedule::STRING                    AS tag_schedule,
       tag_json:retention::STRING                   AS tag_retention,
       DATE_TRUNC('month', b.BillingPeriodStart)    AS billing_month
FROM RAW.FOCUS_BILLING b;

-- Tag coverage by month: the share of dollars a tag can explain
CREATE OR REPLACE VIEW ANALYTICS.TAG_COVERAGE AS
SELECT billing_month,
       SUM(EffectiveCost)                                                  AS total_cost,
       SUM(IFF(tag_business_unit IS NOT NULL, EffectiveCost, 0)) / SUM(EffectiveCost) AS tagged_share
FROM CORE.BILLING GROUP BY 1 ORDER BY 1;

-- Chargeback: tag first, then account owner, then shared costs split by direct cost
CREATE OR REPLACE VIEW ANALYTICS.CHARGEBACK_MONTHLY AS
WITH owned AS (
  SELECT b.billing_month, b.EffectiveCost,
         COALESCE(b.tag_business_unit, a.BusinessUnit) AS owner,
         CASE WHEN b.tag_business_unit IS NOT NULL THEN 'tag'
              WHEN a.BusinessUnit <> 'shared-network' THEN 'account' ELSE 'shared split' END AS method
  FROM CORE.BILLING b LEFT JOIN RAW.ACCOUNT_MAP a ON a.SubAccountId = b.SubAccountId
), direct AS (
  SELECT billing_month, owner, SUM(EffectiveCost) AS direct_cost
  FROM owned WHERE method <> 'shared split' GROUP BY 1, 2
), shared AS (
  SELECT billing_month, SUM(EffectiveCost) AS shared_cost FROM owned WHERE method = 'shared split' GROUP BY 1
)
SELECT d.billing_month, d.owner AS business_unit, d.direct_cost,
       COALESCE(s.shared_cost, 0) * d.direct_cost / SUM(d.direct_cost) OVER (PARTITION BY d.billing_month) AS shared_cost,
       d.direct_cost + shared_cost AS allocated_cost
FROM direct d LEFT JOIN shared s USING (billing_month);

-- Last 30 days of hourly-billed cost per resource, scaled to a month
CREATE OR REPLACE VIEW CORE.RECENT_COST AS
SELECT ResourceId, SUM(EffectiveCost) * 30.4 / 30 AS monthly_cost,
       ANY_VALUE(tag_business_unit) AS business_unit, ANY_VALUE(tag_environment) AS environment,
       ANY_VALUE(tag_schedule) AS schedule, ANY_VALUE(SkuId) AS instance_type
FROM CORE.BILLING
WHERE ConsumedUnit = 'Hours'
  AND ChargePeriodStart > (SELECT MAX(ChargePeriodStart) FROM RAW.FOCUS_BILLING) - 30
GROUP BY 1;

-- W01 idle + W02 oversized (from utilization)
CREATE OR REPLACE VIEW ANALYTICS.WASTE_COMPUTE AS
WITH asof AS (SELECT MAX(UsageDate) AS d FROM RAW.UTILIZATION),
u30 AS (
  SELECT ResourceId, COUNT(*) AS days,
         APPROX_PERCENTILE(CpuP95, 0.95) AS cpu95, APPROX_PERCENTILE(MemP95, 0.95) AS mem95
  FROM RAW.UTILIZATION, asof WHERE UsageDate > asof.d - 30 GROUP BY 1
), u14 AS (
  SELECT ResourceId, COUNT(*) AS d14, MAX(CpuP95) AS max14
  FROM RAW.UTILIZATION, asof WHERE UsageDate > asof.d - 14 GROUP BY 1
)
SELECT r.ResourceId, r.business_unit, r.environment, r.instance_type,
       CASE WHEN u14.d14 = 14 AND u14.max14 < 5 THEN 'W01 idle'
            WHEN u30.cpu95 < 30 AND u30.mem95 < 40 AND NOT i.Autoscale THEN 'W02 oversized' END AS rule,
       IFF(rule = 'W01 idle', r.monthly_cost, r.monthly_cost * 0.5) AS monthly_savings,
       u30.cpu95, u30.mem95, u14.max14
FROM CORE.RECENT_COST r
JOIN u30 USING (ResourceId) JOIN u14 USING (ResourceId)
JOIN RAW.INVENTORY i USING (ResourceId)
WHERE u30.days >= 14 AND rule IS NOT NULL;

-- W05 non-prod running 24x7 that may sleep nights and weekends (run 60 of 168 hours)
CREATE OR REPLACE VIEW ANALYTICS.WASTE_SCHEDULABLE AS
SELECT ResourceId, business_unit, environment, instance_type,
       monthly_cost * (1 - 60 / 168) AS monthly_savings
FROM CORE.RECENT_COST
WHERE environment IN ('dev', 'staging') AND COALESCE(schedule, '') <> 'always-on'
  AND ResourceId NOT IN (SELECT ResourceId FROM ANALYTICS.WASTE_COMPUTE WHERE rule = 'W01 idle')  -- idle: stop, don't schedule
  AND ResourceId IN (SELECT ResourceId FROM RAW.UTILIZATION
                     WHERE UsageDate > (SELECT MAX(UsageDate) FROM RAW.UTILIZATION) - 30
                     GROUP BY 1 HAVING COUNT(*) >= 14);

-- W03 unattached volumes and W04 old snapshots without a retention tag (billed last month)
CREATE OR REPLACE VIEW ANALYTICS.WASTE_STORAGE AS
WITH last_month AS (
  SELECT ResourceId, SUM(EffectiveCost) AS cost, ANY_VALUE(tag_retention) AS retention,
         ANY_VALUE(tag_business_unit) AS business_unit
  FROM CORE.BILLING
  WHERE billing_month = (SELECT MAX(billing_month) FROM CORE.BILLING) GROUP BY 1
)
SELECT 'W03 unattached volume' AS rule, l.ResourceId, l.business_unit, l.cost AS monthly_savings
FROM last_month l JOIN RAW.INVENTORY i USING (ResourceId)
WHERE i.Kind = 'volume' AND i.DetachedDate IS NOT NULL
UNION ALL
SELECT 'W04 old snapshot', l.ResourceId, l.business_unit, l.cost
FROM last_month l JOIN RAW.INVENTORY i USING (ResourceId)
WHERE i.Kind = 'snapshot' AND l.retention IS NULL
  AND DATEDIFF('day', i.StartDate, (SELECT MAX(ChargePeriodStart) FROM RAW.FOCUS_BILLING)) > 180;

-- Savings Plan coverage of eligible compute by month
CREATE OR REPLACE VIEW ANALYTICS.COMMITMENT_COVERAGE AS
SELECT billing_month,
       SUM(IFF(ServiceName = 'Amazon Elastic Compute Cloud' AND ConsumedUnit = 'Hours', ListCost, 0)) AS eligible_on_demand,
       SUM(IFF(PricingCategory = 'Committed' AND ResourceType <> 'savings plan', ListCost, 0)) AS covered_list_cost,
       SUM(IFF(ResourceType = 'savings plan', EffectiveCost, 0)) AS unused_commitment
FROM CORE.BILLING GROUP BY 1 ORDER BY 1;

-- One summary to compare with out/results.json
SELECT 'W01/W02 compute' AS area, COUNT(*) AS findings, ROUND(SUM(monthly_savings)) AS monthly_savings FROM ANALYTICS.WASTE_COMPUTE
UNION ALL SELECT 'W05 schedulable', COUNT(*), ROUND(SUM(monthly_savings)) FROM ANALYTICS.WASTE_SCHEDULABLE
UNION ALL SELECT rule, COUNT(*), ROUND(SUM(monthly_savings)) FROM ANALYTICS.WASTE_STORAGE GROUP BY rule;
