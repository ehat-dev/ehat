test_name: test_inner_query_single_hop
test_filename: test_metric_filter_rendering.py
docstring:
  Tests rendering for a metric filter using a one-hop join in the inner query.
sql_engine: BigQuery
---
-- Join Standard Outputs
-- Select: ['__third_hop_count', 'customer_third_hop_id__customer_id__customer_third_hop_id__paraguayan_customers']
-- Constrain Output with WHERE
-- Select: ['__third_hop_count']
-- Aggregate Inputs for Simple Metrics
-- Compute Metrics via Expressions
-- Write to DataTable
SELECT
  COUNT(DISTINCT third_hop_table_src_22000.customer_third_hop_id) AS third_hop_count
FROM ***************************.third_hop_table third_hop_table_src_22000
LEFT OUTER JOIN (
  -- Read Elements From Semantic Model 'customer_other_data'
  -- Metric Time Dimension 'acquired_ds'
  -- Select: ['__paraguayan_customers', 'customer_id__country', 'customer_id__customer_third_hop_id']
  -- Constrain Output with WHERE
  -- Select: ['__paraguayan_customers', 'customer_id__customer_third_hop_id']
  -- Aggregate Inputs for Simple Metrics
  -- Compute Metrics via Expressions
  -- Select: ['customer_id__customer_third_hop_id', 'customer_id__customer_third_hop_id__paraguayan_customers']
  SELECT
    customer_third_hop_id AS customer_id__customer_third_hop_id
    , SUM(1) AS customer_id__customer_third_hop_id__paraguayan_customers
  FROM ***************************.customer_other_data customer_other_data_src_22000
  WHERE country = 'paraguay'
  GROUP BY
    customer_id__customer_third_hop_id
) subq_35
ON
  third_hop_table_src_22000.customer_third_hop_id = subq_35.customer_id__customer_third_hop_id
WHERE subq_35.customer_id__customer_third_hop_id__paraguayan_customers > 0
