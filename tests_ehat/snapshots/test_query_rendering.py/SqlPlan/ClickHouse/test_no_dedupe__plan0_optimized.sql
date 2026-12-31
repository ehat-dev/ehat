test_name: test_no_dedupe
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
WITH dim_users_latest_with_dim_listings_and_more AS (
  SELECT
    toStartOfMonth(mf_time_spine.ds) AS metric_time__month
    , dim_listings.capacity AS listing__capacity
    , dim_users_latest.home_state_latest AS user__home_state_latest
  FROM ***************************.dim_listings
  CROSS JOIN
    ***************************.mf_time_spine
  FULL OUTER JOIN
    ***************************.dim_users_latest
  ON
    dim_listings.user_id = dim_users_latest.user_id
)

, filtered_dim_users_latest AS (
  SELECT
    listing__capacity
    , metric_time__month
  FROM dim_users_latest_with_dim_listings_and_more
  WHERE user__home_state_latest = 'CA'
)

SELECT
  metric_time__month
  , listing__capacity
FROM filtered_dim_users_latest
SETTINGS join_use_nulls = 1
