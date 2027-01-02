test_name: test_multiple_metrics_no_dimensions
test_filename: test_query_rendering.py
sql_engine: ClickHouse
---
WITH overall_bookings AS (
  SELECT
    CASE WHEN COUNT(*) > 0 THEN SUM(1) END AS bookings
  FROM ***************************.fct_bookings
  WHERE toStartOfDay(ds) BETWEEN '2020-01-01' AND '2020-01-01'
)

, overall_listings AS (
  SELECT
    CASE WHEN COUNT(*) > 0 THEN SUM(1) END AS listings
  FROM ***************************.dim_listings_latest
  WHERE toStartOfDay(created_at) BETWEEN '2020-01-01' AND '2020-01-01'
)

SELECT
  CASE WHEN COUNT(*) > 0 THEN MAX(overall_bookings.bookings) END AS bookings
  , CASE WHEN COUNT(*) > 0 THEN MAX(overall_listings.listings) END AS listings
FROM overall_bookings
CROSS JOIN overall_listings
SETTINGS join_use_nulls = 1
