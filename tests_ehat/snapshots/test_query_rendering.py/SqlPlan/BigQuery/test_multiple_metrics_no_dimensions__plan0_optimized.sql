test_name: test_multiple_metrics_no_dimensions
test_filename: test_query_rendering.py
sql_engine: BigQuery
---
WITH overall_bookings AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    SUM(1) AS bookings
  FROM ***************************.fct_bookings
  WHERE TIMESTAMP_TRUNC(ds, day) BETWEEN '2020-01-01' AND '2020-01-01'
)

, overall_listings AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    SUM(1) AS listings
  FROM ***************************.dim_listings_latest
  WHERE TIMESTAMP_TRUNC(created_at, day) BETWEEN '2020-01-01' AND '2020-01-01'
)

SELECT
  MAX(overall_bookings.bookings) AS bookings
  , MAX(overall_listings.listings) AS listings
FROM overall_bookings
CROSS JOIN
  overall_listings
