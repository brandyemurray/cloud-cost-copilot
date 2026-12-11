-- 02_load.sql: load the staged files. Column names match the CSV headers (FOCUS 1.0 names).
USE WAREHOUSE FINOPS_WH;
USE SCHEMA FINOPS.RAW;

LIST @RAW.FILES;   -- you should see four files

CREATE OR REPLACE TABLE RAW.FOCUS_BILLING (
  BillingCurrency STRING, ChargePeriodStart DATE, ChargePeriodEnd DATE, BillingPeriodStart DATE,
  ProviderName STRING, ChargeCategory STRING, ServiceName STRING, ServiceCategory STRING,
  ResourceId STRING, ResourceType STRING, ChargeDescription STRING, SkuId STRING,
  ConsumedQuantity FLOAT, ConsumedUnit STRING, ListUnitPrice FLOAT, ListCost FLOAT,
  SubAccountId STRING, RegionId STRING, Tags STRING, CommitmentDiscountType STRING,
  PricingCategory STRING, EffectiveCost FLOAT, BilledCost FLOAT, CommitmentDiscountId STRING);

CREATE OR REPLACE TABLE RAW.UTILIZATION (ResourceId STRING, UsageDate DATE, CpuP95 FLOAT, MemP95 FLOAT);

CREATE OR REPLACE TABLE RAW.INVENTORY (
  ResourceId STRING, Kind STRING, InstanceType STRING, BusinessUnit STRING, Environment STRING,
  Tagged BOOLEAN, Schedule STRING, Region STRING, StartDate DATE, EndDate DATE, PricePerHour FLOAT,
  Autoscale BOOLEAN, SizeGB FLOAT, AttachedTo STRING, DetachedDate DATE, Retention STRING);

CREATE OR REPLACE TABLE RAW.ACCOUNT_MAP (SubAccountId STRING, BusinessUnit STRING);

COPY INTO RAW.FOCUS_BILLING FROM @RAW.FILES FILES = ('focus_billing.csv.gz')
  MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE;
COPY INTO RAW.UTILIZATION FROM @RAW.FILES FILES = ('utilization.csv.gz')
  MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE;
COPY INTO RAW.INVENTORY FROM @RAW.FILES FILES = ('inventory_public.csv')
  MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE;
COPY INTO RAW.ACCOUNT_MAP FROM @RAW.FILES FILES = ('account_map.csv')
  MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE;

-- Check: row counts should match the repo (see out/generation.json)
SELECT 'focus_billing' AS t, COUNT(*) AS row_count FROM RAW.FOCUS_BILLING
UNION ALL SELECT 'utilization', COUNT(*) FROM RAW.UTILIZATION
UNION ALL SELECT 'inventory', COUNT(*) FROM RAW.INVENTORY
UNION ALL SELECT 'account_map', COUNT(*) FROM RAW.ACCOUNT_MAP;
