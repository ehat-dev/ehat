test_name: test_inner_query_multi_hop
test_filename: test_metric_filter_rendering.py
docstring:
  Tests rendering for a metric filter using a two-hop join in the inner query.
sql_engine: ClickHouse
---
WITH customer_other_data_with_bridge_table AS (
  SELECT
    toStartOfDay(bridge_table.ds_partitioned) AS ds_partitioned__day
    , bridge_table.account_id AS account_id
    , customer_other_data.customer_third_hop_id AS customer_id__customer_third_hop_id
  FROM ***************************.bridge_table
  LEFT OUTER JOIN
    ***************************.customer_other_data
  ON
    bridge_table.customer_id = customer_other_data.customer_id
)

, txn_count_by_customer_third_hop_id AS (
  SELECT
    customer_other_data_with_bridge_table.customer_id__customer_third_hop_id AS account_id__customer_id__customer_third_hop_id
    , SUM(account_month_txns.txn_count) AS account_id__customer_id__customer_third_hop_id__txn_count
  FROM ***************************.account_month_txns
  LEFT OUTER JOIN
    customer_other_data_with_bridge_table
  ON
    (
      account_month_txns.account_id = customer_other_data_with_bridge_table.account_id
    ) AND (
      toStartOfDay(account_month_txns.ds_partitioned) = customer_other_data_with_bridge_table.ds_partitioned__day
    )
  GROUP BY
    customer_other_data_with_bridge_table.customer_id__customer_third_hop_id
)

, txn_count_by_third_hop_count AS (
  SELECT
    txn_count_by_customer_third_hop_id.account_id__customer_id__customer_third_hop_id__txn_count AS customer_third_hop_id__account_id__customer_id__customer_third_hop_id__txn_count
    , third_hop_table.customer_third_hop_id AS third_hop_count
  FROM ***************************.third_hop_table
  LEFT OUTER JOIN
    txn_count_by_customer_third_hop_id
  ON
    third_hop_table.customer_third_hop_id = txn_count_by_customer_third_hop_id.account_id__customer_id__customer_third_hop_id
)

, distinct_third_hop_count AS (
  SELECT
    third_hop_count AS __third_hop_count
  FROM txn_count_by_third_hop_count
  WHERE customer_third_hop_id__account_id__customer_id__customer_third_hop_id__txn_count > 2
)

SELECT
  COUNT(DISTINCT __third_hop_count) AS third_hop_count
FROM distinct_third_hop_count
SETTINGS join_use_nulls = 1
