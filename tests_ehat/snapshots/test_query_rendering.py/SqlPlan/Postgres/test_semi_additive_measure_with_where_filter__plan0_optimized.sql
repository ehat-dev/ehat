test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: Postgres
---
-- Constrain Output with WHERE
-- Select: ['__current_account_balance_by_user', 'user']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  subq_13."user"
  , SUM(current_account_balance_by_user) AS current_account_balance_by_user
FROM (
  -- Join on MAX(ds) and ['user'] grouping by None
  SELECT
    subq_12."user"
    , account__account_type
    , __current_account_balance_by_user AS current_account_balance_by_user
  FROM (
    -- Read Elements From Semantic Model 'accounts_source'
    -- Metric Time Dimension 'ds'
    -- Select: ['__current_account_balance_by_user', 'account__account_type', 'ds__day', 'user']
    -- Find MAX(ds__day) in each partition
    SELECT
      DATE_TRUNC('day', ds) AS ds__day
      , user_id AS "user"
      , account_type AS account__account_type
      , account_balance AS __current_account_balance_by_user
      , MAX(DATE_TRUNC('day', ds)) OVER (PARTITION BY user_id) AS ds__day__complete
    FROM ***************************.fct_accounts accounts_source_src_28000
  ) subq_12
  WHERE ds__day = ds__day__complete
) subq_13
WHERE account__account_type = 'savings'
GROUP BY
  subq_13."user"
