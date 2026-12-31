test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: ClickHouse
---
WITH fct_accounts_rows AS (
  SELECT
    toStartOfDay(ds) AS ds__day
    , user_id AS user
    , account_type AS account__account_type
    , account_balance AS __current_account_balance_by_user
    , MAX(toStartOfDay(ds)) OVER (PARTITION BY user_id) AS ds__day__complete
  FROM ***************************.fct_accounts
)

, filtered_fct_accounts AS (
  SELECT
    fct_accounts_rows.user
    , account__account_type
    , __current_account_balance_by_user AS current_account_balance_by_user
  FROM fct_accounts_rows
  WHERE ds__day = ds__day__complete
)

, filtered_fct_accounts_2 AS (
  SELECT
    current_account_balance_by_user AS __current_account_balance_by_user
    , filtered_fct_accounts.user
  FROM filtered_fct_accounts
  WHERE account__account_type = 'savings'
)

SELECT
  filtered_fct_accounts_2.user
  , SUM(__current_account_balance_by_user) AS current_account_balance_by_user
FROM filtered_fct_accounts_2
GROUP BY
  filtered_fct_accounts_2.user
SETTINGS join_use_nulls = 1
