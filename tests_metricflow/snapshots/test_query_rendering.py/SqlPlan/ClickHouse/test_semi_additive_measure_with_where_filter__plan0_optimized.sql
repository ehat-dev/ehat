test_name: test_semi_additive_measure_with_where_filter
test_filename: test_query_rendering.py
docstring:
  Tests querying a semi-additive measure with a where filter.
sql_engine: ClickHouse
---
SELECT
  subq_13.user
  , SUM(__current_account_balance_by_user) AS current_account_balance_by_user
FROM (
  SELECT
    ds__day
    , subq_12.user
    , __current_account_balance_by_user
    , MAX(ds__day) OVER (PARTITION BY subq_12.user) AS ds__day__complete
  FROM (
    SELECT
      current_account_balance_by_user AS __current_account_balance_by_user
      , ds__day
      , subq_11.user
    FROM (
      SELECT
        toStartOfDay(ds) AS ds__day
        , user_id AS user
        , account_type AS account__account_type
        , account_balance AS current_account_balance_by_user
      FROM ***************************.fct_accounts accounts_source_src_28000
    ) subq_11
    WHERE account__account_type = 'savings'
  ) subq_12
) subq_13
WHERE ds__day = ds__day__complete
GROUP BY
  subq_13.user
SETTINGS join_use_nulls = 1
