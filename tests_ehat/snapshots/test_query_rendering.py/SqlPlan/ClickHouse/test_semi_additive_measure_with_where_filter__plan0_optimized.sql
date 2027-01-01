test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: ClickHouse
---
SELECT
  subq_12.user
  , SUM(__current_account_balance_by_user) AS current_account_balance_by_user
FROM (
  SELECT
    toStartOfDay(ds) AS ds__day
    , user_id AS user
    , account_type AS account__account_type
    , account_balance AS __current_account_balance_by_user
    , MAX(toStartOfDay(ds)) OVER (PARTITION BY user_id) AS ds__day__complete
  FROM ***************************.fct_accounts accounts_source_src_28000
) subq_12
WHERE (
  account__account_type = 'savings'
) AND (
  ds__day = ds__day__complete
)
GROUP BY
  subq_12.user
SETTINGS join_use_nulls = 1
