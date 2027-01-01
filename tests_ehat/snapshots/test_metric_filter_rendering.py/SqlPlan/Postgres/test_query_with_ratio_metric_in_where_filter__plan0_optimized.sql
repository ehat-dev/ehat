test_name: test_query_with_ratio_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a ratio metric in the query-level where filter.
sql_engine: Postgres
---
WITH dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, fct_bookings_by_listing AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , SUM(1) AS bookings
    , COUNT(DISTINCT guest_id) AS bookers
  FROM ***************************.fct_bookings
  GROUP BY
    listing_id
)

SELECT
  SUM(dim_listings_latest_rows.__listings) AS listings
FROM dim_listings_latest_rows
LEFT OUTER JOIN
  fct_bookings_by_listing
ON
  dim_listings_latest_rows.listing = fct_bookings_by_listing.listing
WHERE (CAST(fct_bookings_by_listing.bookings AS DOUBLE PRECISION) / CAST(NULLIF(fct_bookings_by_listing.bookers, 0) AS DOUBLE PRECISION)) > 1
