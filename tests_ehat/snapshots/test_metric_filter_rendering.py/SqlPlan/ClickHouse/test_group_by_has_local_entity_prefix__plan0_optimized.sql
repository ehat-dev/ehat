test_name: test_group_by_has_local_entity_prefix
test_filename: test_metric_filter_rendering.py
sql_engine: ClickHouse
---
WITH dim_listings_latest_rows AS (
  SELECT
    listing_id AS listing
    , user_id AS user
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, average_booking_value_by_user AS (
  SELECT
    dim_listings_latest_rows.user AS listing__user
    , AVG(fct_bookings.booking_value) AS listing__user__average_booking_value
  FROM ***************************.fct_bookings
  LEFT OUTER JOIN
    dim_listings_latest_rows
  ON
    fct_bookings.listing_id = dim_listings_latest_rows.listing
  GROUP BY
    dim_listings_latest_rows.user
)

, dim_listings_latest_with_average_booking_value_by_user AS (
  SELECT
    average_booking_value_by_user.listing__user__average_booking_value AS user__listing__user__average_booking_value
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    average_booking_value_by_user
  ON
    dim_listings_latest_rows.user = average_booking_value_by_user.listing__user
)

, filtered_dim_listings_latest AS (
  SELECT
    listings AS __listings
  FROM dim_listings_latest_with_average_booking_value_by_user
  WHERE user__listing__user__average_booking_value > 1
)

SELECT
  SUM(__listings) AS listings
FROM filtered_dim_listings_latest
SETTINGS join_use_nulls = 1
