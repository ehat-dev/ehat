test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: Databricks
---
-- Join on MAX(ds) and ['user'] grouping by None
-- Select: ['__current_account_balance_by_user', 'user']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_13.user
  , SUM(__current_account_balance_by_user) AS current_account_balance_by_user
FROM (
  -- Constrain Output with WHERE
  -- Find MAX(ds__day) in each partition
  SELECT
    ds__day
    , subq_11.user
    , current_account_balance_by_user AS __current_account_balance_by_user
    , MAX(ds__day) OVER (PARTITION BY subq_11.user) AS ds__day__complete
  FROM (
    -- Read Elements From Semantic Model 'accounts_source'
    -- Metric Time Dimension 'ds'
    -- Select: ['__current_account_balance_by_user', 'account__account_type', 'ds__day', 'user']
    SELECT
      DATE_TRUNC('day', ds) AS ds__day
      , user_id AS user
      , account_type AS account__account_type
      , account_balance AS current_account_balance_by_user
    FROM ***************************.fct_accounts accounts_source_src_28000
  ) subq_11
  WHERE account__account_type = 'savings'
) subq_13
WHERE ds__day = ds__day__complete
GROUP BY
  subq_13.user
