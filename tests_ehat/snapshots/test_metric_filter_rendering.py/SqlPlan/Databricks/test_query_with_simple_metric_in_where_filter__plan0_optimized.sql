test_name: test_query_with_simple_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a simple metric in the query-level where filter.
sql_engine: Databricks
---
WITH dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_listing AS (
  SELECT
    listing
    , SUM(__bookings) AS listing__bookings
  FROM fct_bookings_rows
  GROUP BY
    listing
)

, dim_listings_latest_with_bookings_by_listing AS (
  SELECT
    bookings_by_listing.listing__bookings AS listing__bookings
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    bookings_by_listing
  ON
    dim_listings_latest_rows.listing = bookings_by_listing.listing
)

SELECT
  SUM(listings) AS listings
FROM dim_listings_latest_with_bookings_by_listing
WHERE listing__bookings > 2
