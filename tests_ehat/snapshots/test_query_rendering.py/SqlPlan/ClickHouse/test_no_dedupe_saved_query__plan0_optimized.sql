test_name: test_no_dedupe_saved_query
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
SELECT
  toStartOfMonth(mf_time_spine.ds) AS metric_time__month
  , dim_listings_latest.capacity AS listing__capacity_latest
FROM ***************************.dim_listings_latest
CROSS JOIN
  ***************************.mf_time_spine
FULL OUTER JOIN
  ***************************.dim_users_latest
ON
  dim_listings_latest.user_id = dim_users_latest.user_id
WHERE dim_users_latest.home_state_latest = 'CA'
SETTINGS join_use_nulls = 1
