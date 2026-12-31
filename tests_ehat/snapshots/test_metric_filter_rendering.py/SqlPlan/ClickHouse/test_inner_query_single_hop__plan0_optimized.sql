test_name: test_inner_query_single_hop
test_filename: test_metric_filter_rendering.py
docstring:
  Tests rendering for a metric filter using a one-hop join in the inner query.
sql_engine: ClickHouse
---
WITH customer_other_data_rows AS (
  SELECT
    customer_third_hop_id AS customer_id__customer_third_hop_id
    , country AS customer_id__country
    , 1 AS paraguayan_customers
  FROM ***************************.customer_other_data
)

, filtered_customer_other_data AS (
  SELECT
    paraguayan_customers AS __paraguayan_customers
    , customer_id__customer_third_hop_id
  FROM customer_other_data_rows
  WHERE customer_id__country = 'paraguay'
)

, paraguayan_customers_by_customer_third_hop_id AS (
  SELECT
    customer_id__customer_third_hop_id
    , SUM(__paraguayan_customers) AS customer_id__customer_third_hop_id__paraguayan_customers
  FROM filtered_customer_other_data
  GROUP BY
    customer_id__customer_third_hop_id
)

, paraguayan_customers_by_third_hop_count AS (
  SELECT
    paraguayan_customers_by_customer_third_hop_id.customer_id__customer_third_hop_id__paraguayan_customers AS customer_third_hop_id__customer_id__customer_third_hop_id__paraguayan_customers
    , third_hop_table.customer_third_hop_id AS third_hop_count
  FROM ***************************.third_hop_table
  LEFT OUTER JOIN
    paraguayan_customers_by_customer_third_hop_id
  ON
    third_hop_table.customer_third_hop_id = paraguayan_customers_by_customer_third_hop_id.customer_id__customer_third_hop_id
)

, distinct_third_hop_count AS (
  SELECT
    third_hop_count AS __third_hop_count
  FROM paraguayan_customers_by_third_hop_count
  WHERE customer_third_hop_id__customer_id__customer_third_hop_id__paraguayan_customers > 0
)

SELECT
  COUNT(DISTINCT __third_hop_count) AS third_hop_count
FROM distinct_third_hop_count
SETTINGS join_use_nulls = 1
