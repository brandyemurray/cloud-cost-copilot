-- 04_forecast.sql: Snowflake ML FORECAST on daily spend, with AI/GPU split out as its own driver.
-- Mirrors the lesson from the Python backtest: one model on the whole bill misses the AI ramp.
USE WAREHOUSE FINOPS_WH;
USE DATABASE FINOPS;
USE SCHEMA ANALYTICS;

CREATE OR REPLACE VIEW ANALYTICS.DAILY_SPEND AS
SELECT ChargePeriodStart::TIMESTAMP_NTZ AS day,
       SUM(IFF(REGEXP_LIKE(SkuId, '^(g|p)[0-9].*'), 0, EffectiveCost)) AS base_cost,
       SUM(IFF(REGEXP_LIKE(SkuId, '^(g|p)[0-9].*'), EffectiveCost, 0)) AS ai_cost
FROM CORE.BILLING
WHERE ResourceType NOT IN ('volume', 'snapshot', 'bucket')   -- monthly storage lines would spike day 1
GROUP BY 1;

CREATE OR REPLACE VIEW ANALYTICS.DAILY_BASE_SPEND AS SELECT day, base_cost FROM ANALYTICS.DAILY_SPEND;

-- Train on the base (non-AI) daily spend. Snowflake picks up weekly and yearly patterns.
CREATE OR REPLACE SNOWFLAKE.ML.FORECAST base_spend_model(
  INPUT_DATA => SYSTEM$REFERENCE('VIEW', 'FINOPS.ANALYTICS.DAILY_BASE_SPEND'),
  TIMESTAMP_COLNAME => 'DAY',
  TARGET_COLNAME => 'BASE_COST');

-- 90 days ahead with an 80% prediction interval (P10 to P90)
CREATE OR REPLACE TABLE ANALYTICS.BASE_FORECAST AS
SELECT * FROM TABLE(base_spend_model!FORECAST(FORECASTING_PERIODS => 90,
                                              CONFIG_OBJECT => {'prediction_interval': 0.8}));

SELECT DATE_TRUNC('month', ts) AS month,
       ROUND(SUM(lower_bound)) AS p10, ROUND(SUM(forecast)) AS p50, ROUND(SUM(upper_bound)) AS p90
FROM ANALYTICS.BASE_FORECAST GROUP BY 1 ORDER BY 1;

-- How the model learned: which features mattered
CALL base_spend_model!EXPLAIN_FEATURE_IMPORTANCE();

-- Stop paying when you're done
ALTER WAREHOUSE FINOPS_WH SUSPEND;
