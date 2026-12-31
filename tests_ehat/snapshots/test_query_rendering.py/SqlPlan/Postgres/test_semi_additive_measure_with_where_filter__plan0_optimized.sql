test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: Postgres
---
WITH fct_accounts_rows AS (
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
)

, filtered_fct_accounts AS (
  SELECT
    fct_accounts_rows."user"
    , account__account_type
    , __current_account_balance_by_user AS current_account_balance_by_user
  FROM fct_accounts_rows
  WHERE ds__day = ds__day__complete
)

SELECT
  filtered_fct_accounts."user"
  , SUM(current_account_balance_by_user) AS current_account_balance_by_user
FROM filtered_fct_accounts
WHERE account__account_type = 'savings'
GROUP BY
  filtered_fct_accounts."user"
