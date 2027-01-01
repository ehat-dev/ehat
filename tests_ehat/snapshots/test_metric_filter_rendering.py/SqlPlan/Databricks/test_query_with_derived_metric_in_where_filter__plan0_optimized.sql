test_name: test_query_with_derived_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a derived metric in the query-level where filter.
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

, booking_value_by_listing AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , SUM(booking_value) AS booking_value
  FROM ***************************.fct_bookings
  GROUP BY
    listing_id
)

, fct_views_rows AS (
  -- Read Elements From Semantic Model 'views_source'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , 1 AS __views
  FROM ***************************.fct_views
)

, views_by_listing AS (
  SELECT
    listing
    , SUM(__views) AS views
  FROM fct_views_rows
  GROUP BY
    listing
)

, booking_value_and_views_by_listing AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(booking_value_by_listing.listing, views_by_listing.listing) AS listing
    , MAX(booking_value_by_listing.booking_value) AS booking_value
    , MAX(views_by_listing.views) AS views
  FROM booking_value_by_listing
  FULL OUTER JOIN
    views_by_listing
  ON
    booking_value_by_listing.listing = views_by_listing.listing
  GROUP BY
    COALESCE(booking_value_by_listing.listing, views_by_listing.listing)
)

, views_times_booking_value_by_listing AS (
  SELECT
    listing
    , booking_value * views AS listing__views_times_booking_value
  FROM booking_value_and_views_by_listing
)

, dim_listings_latest_with_views_times_booking_value_by_list AS (
  SELECT
    views_times_booking_value_by_listing.listing__views_times_booking_value AS listing__views_times_booking_value
    , dim_listings_latest_rows.__listings AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    views_times_booking_value_by_listing
  ON
    dim_listings_latest_rows.listing = views_times_booking_value_by_listing.listing
)

SELECT
  SUM(listings) AS listings
FROM dim_listings_latest_with_views_times_booking_value_by_list
WHERE listing__views_times_booking_value > 1
