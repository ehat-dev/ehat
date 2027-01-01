test_name: test_no_dedupe
test_filename: test_query_rendering.py
sql_engine: Databricks
---
-- Join Standard Outputs
-- Select: ['listing__capacity', 'user__home_state_latest', 'metric_time__month']
-- Constrain Output with WHERE
-- Select: ['listing__capacity', 'metric_time__month']
-- Write to DataTable
SELECT
  DATE_TRUNC('month', time_spine_src_26006.ds) AS metric_time__month
  , listings_src_26000.capacity AS listing__capacity
FROM ***************************.dim_listings listings_src_26000
CROSS JOIN
  ***************************.mf_time_spine time_spine_src_26006
FULL OUTER JOIN
  ***************************.dim_users_latest users_latest_src_26000
ON
  listings_src_26000.user_id = users_latest_src_26000.user_id
WHERE users_latest_src_26000.home_state_latest = 'CA'
