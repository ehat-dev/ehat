test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: Postgres
---
SELECT
  fct_accounts_rows."user"
  , SUM(__current_account_balance_by_user) AS current_account_balance_by_user
FROM (
  -- Read Elements From Semantic Model 'accounts_source'
  -- Metric Time Dimension 'ds'
  -- Find MAX(ds__day) in each partition
  SELECT
    DATE_TRUNC('day', ds) AS ds__day
    , user_id AS "user"
    , account_type AS account__account_type
    , account_balance AS __current_account_balance_by_user
    , MAX(DATE_TRUNC('day', ds)) OVER (PARTITION BY user_id) AS ds__day__complete
  FROM ***************************.fct_accounts
) fct_accounts_rows
WHERE (
  account__account_type = 'savings'
) AND (
  ds__day = ds__day__complete
)
GROUP BY
  fct_accounts_rows."user"
