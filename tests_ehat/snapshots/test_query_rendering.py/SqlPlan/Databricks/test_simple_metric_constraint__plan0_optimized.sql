test_name: test_simple_metric_constraint
test_filename: test_query_rendering.py
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
    , booking_value AS __average_booking_value
  FROM ***************************.fct_bookings
)

, fct_bookings_by_day AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , AVG(fct_bookings_rows.__average_booking_value) AS average_booking_value
    , SUM(fct_bookings_rows.__bookings) AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
  WHERE dim_listings_latest.is_lux
  GROUP BY
    fct_bookings_rows.metric_time__day
)

, booking_value_by_day AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(booking_value) AS booking_value
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('day', ds)
)

, fct_bookings_and_booking_value_by_day AS (
  -- Combine Aggregated Outputs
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
