test_name: test_no_dedupe_saved_query
test_filename: test_query_rendering.py
sql_engine: BigQuery
---
SELECT
  metric_time__month
  , listing__capacity_latest
FROM (
  SELECT
    TIMESTAMP_TRUNC(mf_time_spine.ds, month) AS metric_time__month
    , dim_listings_latest.capacity AS listing__capacity_latest
    , dim_users_latest.home_state_latest AS user__home_state_latest
  FROM ***************************.dim_listings_latest
  CROSS JOIN
    ***************************.mf_time_spine
  FULL OUTER JOIN
    ***************************.dim_users_latest
  ON
    dim_listings_latest.user_id = dim_users_latest.user_id
) dim_users_latest_with_dim_listings_latest_and_more
WHERE user__home_state_latest = 'CA'
