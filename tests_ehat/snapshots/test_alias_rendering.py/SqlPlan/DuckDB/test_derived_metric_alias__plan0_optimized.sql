test_name: test_derived_metric_alias
test_filename: test_alias_rendering.py
docstring:
  Tests a plan with an aliased metric.
sql_engine: DuckDB
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , booking_value AS __booking_value
  FROM ***************************.fct_bookings
)

, booking_value_by_listing AS (
  SELECT
    listing
    , SUM(__booking_value) AS booking_value
  FROM fct_bookings_rows
  GROUP BY
    listing
)

, booking_fees_by_listing AS (
  SELECT
    listing
    , booking_value * 0.05 AS listing__booking_fees
  FROM booking_value_by_listing
)

, fct_bookings_with_booking_fees_by_listing AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , booking_fees_by_listing.listing__booking_fees AS listing__booking_fees
    , fct_bookings_rows.__booking_value AS booking_value
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    booking_fees_by_listing
  ON
    fct_bookings_rows.listing = booking_fees_by_listing.listing
)

, booking_value_by_day AS (
  SELECT
    metric_time__day
    , SUM(booking_value) AS booking_value
  FROM fct_bookings_with_booking_fees_by_listing
  WHERE listing__booking_fees > 2
  GROUP BY
    metric_time__day
)

SELECT
  metric_time__day
  , booking_value * 0.05 AS bookings_alias
FROM booking_value_by_day
ORDER BY bookings_alias
