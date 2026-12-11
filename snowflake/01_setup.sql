-- 01_setup.sql: database, schemas, warehouse, stage, file format
-- Run as ACCOUNTADMIN (or a role with CREATE DATABASE / CREATE WAREHOUSE) in a Snowsight worksheet.

CREATE WAREHOUSE IF NOT EXISTS FINOPS_WH
  WAREHOUSE_SIZE = 'XSMALL'
  AUTO_SUSPEND = 60          -- seconds idle before it stops billing
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE;

CREATE DATABASE IF NOT EXISTS FINOPS;
CREATE SCHEMA IF NOT EXISTS FINOPS.RAW;        -- files as delivered
CREATE SCHEMA IF NOT EXISTS FINOPS.CORE;       -- cleaned, typed views
CREATE SCHEMA IF NOT EXISTS FINOPS.ANALYTICS;  -- chargeback, waste, commitments, forecast

USE WAREHOUSE FINOPS_WH;
USE DATABASE FINOPS;
USE SCHEMA RAW;

CREATE OR REPLACE FILE FORMAT RAW.CSV_HEADER
  TYPE = CSV
  PARSE_HEADER = TRUE                      -- read column names from the first row
  FIELD_OPTIONALLY_ENCLOSED_BY = '"'
  NULL_IF = ('')
  EMPTY_FIELD_AS_NULL = TRUE
  COMPRESSION = AUTO;                      -- handles the .gz files

CREATE OR REPLACE STAGE RAW.FILES FILE_FORMAT = RAW.CSV_HEADER;

-- Next: upload these files from the repo's out/ folder to @FINOPS.RAW.FILES
-- (Snowsight: Data > Databases > FINOPS > RAW > Stages > FILES > + Files):
--   focus_billing.csv.gz, utilization.csv.gz, inventory_public.csv, account_map.csv
