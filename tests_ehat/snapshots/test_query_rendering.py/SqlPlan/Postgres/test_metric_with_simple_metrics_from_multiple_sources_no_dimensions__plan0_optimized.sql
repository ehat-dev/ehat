test_name: test_metric_with_simple_metrics_from_multiple_sources_no_dimensions
test_filename: test_query_rendering.py
sql_engine: Postgres
---
WITH overall_bookings AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    SUM(1) AS bookings
  FROM ***************************.fct_bookings
)

, overall_listings AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    SUM(1) AS listings
  FROM ***************************.dim_listings_latest
)

SELECT
  CAST(MAX(overall_bookings.bookings) AS DOUBLE PRECISION) / CAST(NULLIF(MAX(overall_listings.listings), 0) AS DOUBLE PRECISION) AS bookings_per_listing
FROM overall_bookings
CROSS JOIN
  overall_listings
