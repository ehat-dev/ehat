test_name: test_metric_with_simple_metrics_from_multiple_sources_no_dimensions
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
WITH overall_bookings AS (
  SELECT
    SUM(1) AS bookings
  FROM ***************************.fct_bookings
)

, overall_listings AS (
  SELECT
    SUM(1) AS listings
  FROM ***************************.dim_listings_latest
)

SELECT
  CAST(MAX(overall_bookings.bookings) AS Nullable(Float64)) / CAST(NULLIF(MAX(overall_listings.listings), 0) AS Nullable(Float64)) AS bookings_per_listing
FROM overall_bookings
CROSS JOIN
  overall_listings
SETTINGS join_use_nulls = 1
