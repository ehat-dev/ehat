test_name: test_simple_metric_constraint
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
WITH fct_bookings_rows AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
    , booking_value AS __average_booking_value
    , booking_value AS __booking_value
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , dim_listings_latest.is_lux AS listing__is_lux_latest
    , fct_bookings_rows.__bookings AS bookings
    , fct_bookings_rows.__average_booking_value AS average_booking_value
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, filtered_fct_bookings AS (
  SELECT
    bookings AS __bookings
    , average_booking_value AS __average_booking_value
    , metric_time__day
  FROM fct_bookings_with_dim_listings_latest
  WHERE listing__is_lux_latest
)

, fct_bookings_by_day AS (
  SELECT
    metric_time__day
    , AVG(__average_booking_value) AS average_booking_value
    , SUM(__bookings) AS bookings
  FROM filtered_fct_bookings
  GROUP BY
    metric_time__day
)

, booking_value_by_day AS (
  SELECT
    metric_time__day
    , SUM(__booking_value) AS booking_value
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, fct_bookings_and_booking_value_by_day AS (
  SELECT
    COALESCE(fct_bookings_by_day.metric_time__day, booking_value_by_day.metric_time__day) AS metric_time__day
    , MAX(fct_bookings_by_day.average_booking_value) AS average_booking_value
    , MAX(fct_bookings_by_day.bookings) AS bookings
    , MAX(booking_value_by_day.booking_value) AS booking_value
  FROM fct_bookings_by_day
  FULL OUTER JOIN
    booking_value_by_day
  ON
    fct_bookings_by_day.metric_time__day = booking_value_by_day.metric_time__day
  GROUP BY
    COALESCE(fct_bookings_by_day.metric_time__day, booking_value_by_day.metric_time__day)
)

SELECT
  metric_time__day
  , average_booking_value * bookings / NULLIF(booking_value, 0) AS lux_booking_value_rate_expr
FROM fct_bookings_and_booking_value_by_day
SETTINGS join_use_nulls = 1
