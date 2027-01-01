test_name: test_metric_time_filter_with_two_targets
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests pushdown optimization for a simple metric time predicate through a single join.

  This is currently a no-op for the pushdown optimizer.
  TODO: support metric time pushdown
sql_engine: Databricks
---
SELECT
  dim_listings_latest.country AS listing__country_latest
  , SUM(fct_bookings_rows.__bookings) AS bookings
FROM (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
) fct_bookings_rows
LEFT OUTER JOIN
  ***************************.dim_listings_latest
ON
  fct_bookings_rows.listing = dim_listings_latest.listing_id
WHERE fct_bookings_rows.metric_time__day = '2024-01-01'
GROUP BY
  dim_listings_latest.country
