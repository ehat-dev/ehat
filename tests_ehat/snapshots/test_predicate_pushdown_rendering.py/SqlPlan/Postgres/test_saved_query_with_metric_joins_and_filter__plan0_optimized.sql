test_name: test_saved_query_with_metric_joins_and_filter
test_filename: test_predicate_pushdown_rendering.py
docstring:
  Tests rendering a query where we join to a time spine and query the filter input.

  This should produce a SQL query that applies the filter outside of the time spine join.
sql_engine: Postgres
---
WITH dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
    , is_lux AS is_lux_latest
    , capacity AS capacity_latest
  FROM ***************************.dim_listings_latest
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, fct_bookings_with_dim_listings_latest AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , dim_listings_latest_rows.is_lux_latest AS listing__is_lux_latest
    , dim_listings_latest_rows.capacity_latest AS listing__capacity_latest
    , fct_bookings_rows.__bookings AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    dim_listings_latest_rows
  ON
    fct_bookings_rows.listing = dim_listings_latest_rows.listing
)

, bookings_by_capacity_latest AS (
  SELECT
    listing__capacity_latest
    , SUM(bookings) AS bookings
  FROM fct_bookings_with_dim_listings_latest
  WHERE (listing__is_lux_latest) AND (metric_time__day >= '2020-01-02')
  GROUP BY
    listing__capacity_latest
)

, fct_views_rows AS (
  -- Read Elements From Semantic Model 'views_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS __views
  FROM ***************************.fct_views
)

, fct_views_with_dim_listings_latest AS (
  SELECT
    fct_views_rows.metric_time__day AS metric_time__day
    , dim_listings_latest_rows.is_lux_latest AS listing__is_lux_latest
    , dim_listings_latest_rows.capacity_latest AS listing__capacity_latest
    , fct_views_rows.__views AS views
  FROM fct_views_rows
  LEFT OUTER JOIN
    dim_listings_latest_rows
  ON
    fct_views_rows.listing = dim_listings_latest_rows.listing
)

, views_by_capacity_latest AS (
  SELECT
    listing__capacity_latest
    , SUM(views) AS views
  FROM fct_views_with_dim_listings_latest
  WHERE (listing__is_lux_latest) AND (metric_time__day >= '2020-01-02')
  GROUP BY
    listing__capacity_latest
)

, bookings_and_views_by_capacity_latest AS (
  -- Combine Aggregated Outputs
  SELECT
    COALESCE(bookings_by_capacity_latest.listing__capacity_latest, views_by_capacity_latest.listing__capacity_latest) AS listing__capacity_latest
    , MAX(bookings_by_capacity_latest.bookings) AS bookings
    , MAX(views_by_capacity_latest.views) AS views
  FROM bookings_by_capacity_latest
  FULL OUTER JOIN
    views_by_capacity_latest
  ON
    bookings_by_capacity_latest.listing__capacity_latest = views_by_capacity_latest.listing__capacity_latest
  GROUP BY
    COALESCE(bookings_by_capacity_latest.listing__capacity_latest, views_by_capacity_latest.listing__capacity_latest)
)

SELECT
  listing__capacity_latest
  , bookings
  , views
  , CAST(bookings AS DOUBLE PRECISION) / CAST(NULLIF(views, 0) AS DOUBLE PRECISION) AS bookings_per_view
FROM bookings_and_views_by_capacity_latest
