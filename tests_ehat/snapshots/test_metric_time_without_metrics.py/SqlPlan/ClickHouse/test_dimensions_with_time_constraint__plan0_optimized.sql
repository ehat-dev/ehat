test_name: test_dimensions_with_time_constraint
test_filename: test_metric_time_without_metrics.py
sql_engine: ClickHouse
---
SELECT
  mf_time_spine.ds AS metric_time__day
  , dim_listings_latest.is_lux AS listing__is_lux_latest
  , dim_users_latest.home_state_latest AS user__home_state_latest
FROM ***************************.dim_listings_latest
CROSS JOIN
  ***************************.mf_time_spine
FULL OUTER JOIN
  ***************************.dim_users_latest
ON
  dim_listings_latest.user_id = dim_users_latest.user_id
WHERE mf_time_spine.ds BETWEEN '2020-01-01' AND '2020-01-03'
GROUP BY
  mf_time_spine.ds
  , dim_listings_latest.is_lux
  , dim_users_latest.home_state_latest
SETTINGS join_use_nulls = 1
