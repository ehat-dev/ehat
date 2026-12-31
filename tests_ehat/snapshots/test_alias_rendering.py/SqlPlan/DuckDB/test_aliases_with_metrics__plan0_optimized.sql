test_name: test_aliases_with_metrics
test_filename: test_alias_rendering.py
docstring:
  Tests a metric query with various aliases.
sql_engine: DuckDB
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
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

, fct_bookings_with_booking_fees_by_listing_and_more AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , fct_bookings_rows.listing AS listing
    , dim_listings_latest.capacity AS listing__capacity_latest
    , booking_fees_by_listing.listing__booking_fees AS listing__booking_fees
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    booking_fees_by_listing
  ON
    fct_bookings_rows.listing = booking_fees_by_listing.listing
  LEFT OUTER JOIN
    ***************************.dim_listings_latest
  ON
    fct_bookings_rows.listing = dim_listings_latest.listing_id
)

SELECT
  metric_time__day AS booking_day
  , listing AS listing_id
  , listing__capacity_latest AS listing_capacity
  , SUM(bookings) AS bookings_alias
FROM fct_bookings_with_booking_fees_by_listing_and_more
WHERE listing__booking_fees > 2
GROUP BY
  metric_time__day
  , listing
  , listing__capacity_latest
ORDER BY bookings_alias, booking_day, listing_capacity, listing_id
