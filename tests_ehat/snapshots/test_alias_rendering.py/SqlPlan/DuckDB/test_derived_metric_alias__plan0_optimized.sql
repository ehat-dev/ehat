test_name: test_derived_metric_alias
test_filename: test_alias_rendering.py
docstring:
  Tests a plan with an aliased metric.
sql_engine: DuckDB
---
WITH booking_value_by_listing AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , SUM(booking_value) AS booking_value
  FROM ***************************.fct_bookings
  GROUP BY
    listing_id
)

, booking_fees_by_listing AS (
  SELECT
    listing
    , booking_value * 0.05 AS listing__booking_fees
  FROM booking_value_by_listing
)

, booking_value_by_day AS (
  SELECT
    DATE_TRUNC('day', fct_bookings.ds) AS metric_time__day
    , SUM(fct_bookings.booking_value) AS booking_value
  FROM ***************************.fct_bookings
  LEFT OUTER JOIN
    booking_fees_by_listing
  ON
    fct_bookings.listing_id = booking_fees_by_listing.listing
  WHERE booking_fees_by_listing.listing__booking_fees > 2
  GROUP BY
    DATE_TRUNC('day', fct_bookings.ds)
)

SELECT
  metric_time__day
  , booking_value * 0.05 AS bookings_alias
FROM booking_value_by_day
ORDER BY bookings_alias
