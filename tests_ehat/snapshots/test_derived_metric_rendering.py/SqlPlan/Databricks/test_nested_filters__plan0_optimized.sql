test_name: test_nested_filters
test_filename: test_derived_metric_rendering.py
docstring:
  Tests derived metric rendering for a nested derived metric with filters on the outer metric spec.
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , is_instant AS booking__is_instant
    , 1 AS __bookings
    , booking_value AS __average_booking_value
    , booking_value AS __booking_value
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.booking__is_instant AS booking__is_instant
    , dim_listings_latest.is_lux AS listing__is_lux_latest
    , fct_bookings_rows.__bookings AS bookings
    , fct_bookings_rows.__average_booking_value AS average_booking_value
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

, overall_fct_bookings AS (
  SELECT
    AVG(average_booking_value) AS average_booking_value
    , SUM(bookings) AS bookings
  FROM fct_bookings_with_dim_listings_latest
  WHERE (listing__is_lux_latest) AND (booking__is_instant)
)

, fct_bookings_rows_2 AS (
  SELECT
    booking__is_instant
    , __booking_value AS booking_value
  FROM fct_bookings_rows
)

, overall_booking_value AS (
  SELECT
    SUM(booking_value) AS booking_value
  FROM fct_bookings_rows_2
  WHERE booking__is_instant
)

, overall_fct_bookings_and_booking_value AS (
  -- Combine Aggregated Outputs
  SELECT
    MAX(overall_fct_bookings.average_booking_value) AS average_booking_value
    , MAX(overall_fct_bookings.bookings) AS bookings
    , MAX(overall_booking_value.booking_value) AS booking_value
  FROM overall_fct_bookings
  CROSS JOIN
    overall_booking_value
)

, overall_instant_lux_booking_value_rate AS (
  SELECT
    average_booking_value * bookings / NULLIF(booking_value, 0) AS instant_lux_booking_value_rate
  FROM overall_fct_bookings_and_booking_value
)

SELECT
  instant_lux_booking_value_rate AS instant_lux_booking_value_rate
FROM overall_instant_lux_booking_value_rate
