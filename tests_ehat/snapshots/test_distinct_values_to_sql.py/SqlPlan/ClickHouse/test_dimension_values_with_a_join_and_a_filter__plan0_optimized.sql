test_name: test_dimension_values_with_a_join_and_a_filter
test_filename: test_distinct_values_to_sql.py
docstring:
  Tests querying 2 dimensions that require a join and a filter.
sql_engine: ClickHouse
---
WITH dim_users_latest_with_dim_listings_latest AS (
  SELECT
    dim_listings_latest.is_lux AS listing__is_lux_latest
    , dim_users_latest.home_state_latest AS user__home_state_latest
  FROM ***************************.dim_listings_latest
  FULL OUTER JOIN
    ***************************.dim_users_latest
  ON
    dim_listings_latest.user_id = dim_users_latest.user_id
)

, filtered_dim_users_latest AS (
  SELECT
    listing__is_lux_latest
    , user__home_state_latest
  FROM dim_users_latest_with_dim_listings_latest
  WHERE user__home_state_latest = 'us'
)

SELECT
  listing__is_lux_latest
  , user__home_state_latest
FROM filtered_dim_users_latest
GROUP BY
  listing__is_lux_latest
  , user__home_state_latest
SETTINGS join_use_nulls = 1
