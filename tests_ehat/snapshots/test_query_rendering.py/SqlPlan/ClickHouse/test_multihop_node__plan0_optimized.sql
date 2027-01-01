test_name: test_multihop_node
test_filename: test_query_rendering.py
docstring:
  Tests converting a dataflow plan to a SQL query plan where there is a join between 1 simple-metric input and 2 dimensions.
sql_engine: ClickHouse
---
SELECT
  bridge_table_with_customer_table.customer_id__customer_name AS account_id__customer_id__customer_name
  , SUM(account_month_txns.txn_count) AS txn_count
FROM ***************************.account_month_txns
LEFT OUTER JOIN (
  SELECT
    toStartOfDay(bridge_table.ds_partitioned) AS ds_partitioned__day
    , bridge_table.account_id AS account_id
    , customer_table.customer_name AS customer_id__customer_name
  FROM ***************************.bridge_table
  LEFT OUTER JOIN
    ***************************.customer_table
  ON
    (
      bridge_table.customer_id = customer_table.customer_id
    ) AND (
      toStartOfDay(bridge_table.ds_partitioned) = toStartOfDay(customer_table.ds_partitioned)
    )
) bridge_table_with_customer_table
ON
  (
    account_month_txns.account_id = bridge_table_with_customer_table.account_id
  ) AND (
    toStartOfDay(account_month_txns.ds_partitioned) = bridge_table_with_customer_table.ds_partitioned__day
  )
GROUP BY
  bridge_table_with_customer_table.customer_id__customer_name
SETTINGS join_use_nulls = 1
