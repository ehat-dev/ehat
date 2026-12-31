test_name: test_metric_with_metric_in_where_filter
test_filename: test_metric_filter_rendering.py
docstring:
  Tests a query with a metric in the metric-level where filter.
sql_engine: BigQuery
---
WITH dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(created_at, day) AS metric_time__day
    , listing_id AS listing
    , 1 AS __active_listings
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
    dim_listings_latest_rows.metric_time__day AS metric_time__day
    , bookings_by_listing.listing__bookings AS listing__bookings
    , dim_listings_latest_rows.__active_listings AS active_listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    bookings_by_listing
  ON
    dim_listings_latest_rows.listing = bookings_by_listing.listing
)

SELECT
  metric_time__day
  , SUM(active_listings) AS active_listings
FROM dim_listings_latest_with_bookings_by_listing
WHERE listing__bookings > 2
GROUP BY
  metric_time__day
