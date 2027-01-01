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
  FROM ***************************.fct_bookings
)

, booking_value_by_listing AS (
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

SELECT
  fct_bookings_rows.metric_time__day AS booking_day
  , fct_bookings_rows.listing AS listing_id
  , dim_listings_latest.capacity AS listing_capacity
  , SUM(fct_bookings_rows.__bookings) AS bookings_alias
FROM fct_bookings_rows
LEFT OUTER JOIN
  booking_fees_by_listing
ON
  fct_bookings_rows.listing = booking_fees_by_listing.listing
LEFT OUTER JOIN
  ***************************.dim_listings_latest
ON
  fct_bookings_rows.listing = dim_listings_latest.listing_id
WHERE booking_fees_by_listing.listing__booking_fees > 2
GROUP BY
  fct_bookings_rows.metric_time__day
  , fct_bookings_rows.listing
  , dim_listings_latest.capacity
ORDER BY bookings_alias, booking_day, listing_capacity, listing_id
