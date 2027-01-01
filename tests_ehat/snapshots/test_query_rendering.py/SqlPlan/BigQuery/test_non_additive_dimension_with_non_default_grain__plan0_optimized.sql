test_name: test_non_additive_dimension_with_non_default_grain
test_filename: test_query_rendering.py
docstring:
  Tests querying a metric with a non-additive agg_time_dimension that has non-default granularity.
sql_engine: BigQuery
---
SELECT
  SUM(__total_account_balance_first_day_of_month) AS total_account_balance_first_day_of_month
FROM (
  -- Read Elements From Semantic Model 'accounts_source'
  -- Metric Time Dimension 'ds_month'
  -- Find MIN(ds_month__month) in each partition
  SELECT
    TIMESTAMP_TRUNC(ds_month, month) AS ds_month__month
    , account_balance AS __total_account_balance_first_day_of_month
    , MIN(TIMESTAMP_TRUNC(ds_month, month)) OVER () AS ds_month__month__complete
  FROM ***************************.fct_accounts
) fct_accounts_rows
WHERE ds_month__month = ds_month__month__complete
