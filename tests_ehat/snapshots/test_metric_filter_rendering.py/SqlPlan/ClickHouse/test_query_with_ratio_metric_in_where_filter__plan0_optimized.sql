test_name: test_query_with_ratio_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a ratio metric in the query-level where filter.
sql_engine: ClickHouse
---
WITH dim_listings_latest_rows AS (
  SELECT
    listing_id AS listing
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, bookings_per_booker_by_listing AS (
  SELECT
    listing_id AS listing
    , CAST(SUM(1) AS Nullable(Float64)) / CAST(NULLIF(COUNT(DISTINCT guest_id), 0) AS Nullable(Float64)) AS listing__bookings_per_booker
  FROM ***************************.fct_bookings
  GROUP BY listing_id
)

SELECT
  CASE WHEN COUNT(*) > 0 THEN SUM(dim_listings_latest_rows.__listings) END AS listings
FROM dim_listings_latest_rows
INNER JOIN bookings_per_booker_by_listing
  ON dim_listings_latest_rows.listing = bookings_per_booker_by_listing.listing
WHERE bookings_per_booker_by_listing.listing__bookings_per_booker > 1
SETTINGS join_use_nulls = 1
