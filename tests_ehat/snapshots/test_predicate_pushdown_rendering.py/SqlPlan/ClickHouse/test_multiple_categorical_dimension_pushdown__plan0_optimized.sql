test_name: test_multiple_categorical_dimension_pushdown
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we expect predicate pushdown for more than one categorical dimension.
sql_engine: ClickHouse
---
WITH dim_listings_latest_rows AS (
  SELECT
    user_id AS user
    , is_lux AS listing__is_lux_latest
    , capacity AS listing__capacity_latest
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, dim_listings_latest_with_dim_users_latest AS (
  SELECT
    dim_listings_latest_rows.listing__is_lux_latest AS listing__is_lux_latest
    , dim_listings_latest_rows.listing__capacity_latest AS listing__capacity_latest
    , dim_users_latest.home_state_latest AS user__home_state_latest
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    ***************************.dim_users_latest
  ON
    dim_listings_latest_rows.user = dim_users_latest.user_id
)

, filtered_dim_listings_latest AS (
  SELECT
    listings AS __listings
    , user__home_state_latest
  FROM dim_listings_latest_with_dim_users_latest
  WHERE listing__is_lux_latest OR listing__capacity_latest > 4
)

SELECT
  user__home_state_latest
  , SUM(__listings) AS listings
FROM filtered_dim_listings_latest
GROUP BY
  user__home_state_latest
SETTINGS join_use_nulls = 1
