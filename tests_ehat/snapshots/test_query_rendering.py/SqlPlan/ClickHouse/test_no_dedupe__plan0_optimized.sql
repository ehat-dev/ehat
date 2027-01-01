test_name: test_no_dedupe
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
SELECT
  toStartOfMonth(mf_time_spine.ds) AS metric_time__month
  , dim_listings.capacity AS listing__capacity
FROM ***************************.dim_listings
CROSS JOIN
  ***************************.mf_time_spine
FULL OUTER JOIN
  ***************************.dim_users_latest
ON
  dim_listings.user_id = dim_users_latest.user_id
WHERE dim_users_latest.home_state_latest = 'CA'
SETTINGS join_use_nulls = 1
