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

, fct_bookings_rows AS (
  SELECT
    listing_id AS listing
    , 1 AS __bookings
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
)

, fct_bookings_by_listing AS (
  SELECT
    listing
    , SUM(__bookings) AS bookings
    , COUNT(DISTINCT __bookers) AS bookers
  FROM fct_bookings_rows
  GROUP BY
    listing
)

, dim_listings_latest_with_fct_bookings_by_listing AS (
  SELECT
    CAST(fct_bookings_by_listing.bookings AS Nullable(Float64)) / CAST(NULLIF(fct_bookings_by_listing.bookers, 0) AS Nullable(Float64)) AS listing__bookings_per_booker
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    fct_bookings_by_listing
  ON
    dim_listings_latest_rows.listing = fct_bookings_by_listing.listing
)

, filtered_dim_listings_latest AS (
  SELECT
    listings AS __listings
  FROM dim_listings_latest_with_fct_bookings_by_listing
  WHERE listing__bookings_per_booker > 1
)

SELECT
  SUM(__listings) AS listings
FROM filtered_dim_listings_latest
SETTINGS join_use_nulls = 1
