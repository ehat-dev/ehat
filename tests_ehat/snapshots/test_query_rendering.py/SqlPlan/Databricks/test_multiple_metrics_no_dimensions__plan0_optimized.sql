test_name: test_multiple_metrics_no_dimensions
test_filename: test_query_rendering.py
sql_engine: Databricks
---
WITH overall_bookings AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    SUM(1) AS bookings
  FROM ***************************.fct_bookings
  WHERE DATE_TRUNC('day', ds) BETWEEN '2020-01-01' AND '2020-01-01'
)

, overall_listings AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    SUM(1) AS listings
  FROM ***************************.dim_listings_latest
  WHERE DATE_TRUNC('day', created_at) BETWEEN '2020-01-01' AND '2020-01-01'
)

SELECT
  MAX(overall_bookings.bookings) AS bookings
  , MAX(overall_listings.listings) AS listings
FROM overall_bookings
CROSS JOIN
  overall_listings
