test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: ClickHouse
---
SELECT
  subq_14.user
  , SUM(__current_account_balance_by_user) AS current_account_balance_by_user
FROM (
  SELECT
    current_account_balance_by_user AS __current_account_balance_by_user
    , subq_13.user
  FROM (
    SELECT
      subq_12.user
      , account__account_type
      , __current_account_balance_by_user AS current_account_balance_by_user
    FROM (
      SELECT
        toStartOfDay(ds) AS ds__day
        , user_id AS user
        , account_type AS account__account_type
        , account_balance AS __current_account_balance_by_user
        , MAX(toStartOfDay(ds)) OVER (PARTITION BY user_id) AS ds__day__complete
      FROM ***************************.fct_accounts accounts_source_src_28000
    ) subq_12
    WHERE ds__day = ds__day__complete
  ) subq_13
  WHERE account__account_type = 'savings'
) subq_14
GROUP BY
  subq_14.user
SETTINGS join_use_nulls = 1
