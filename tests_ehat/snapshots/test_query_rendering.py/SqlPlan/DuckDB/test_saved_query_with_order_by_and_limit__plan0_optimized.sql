test_name: test_saved_query_with_order_by_and_limit
test_filename: test_query_rendering.py
sql_engine: DuckDB
---
WITH dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    listing_id AS listing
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

, bookings_by_day_and_capacity_latest AS (
  SELECT
    fct_bookings_rows.metric_time__day AS metric_time__day
    , dim_listings_latest_rows.capacity_latest AS listing__capacity_latest
    , SUM(fct_bookings_rows.__bookings) AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    dim_listings_latest_rows
  ON
    fct_bookings_rows.listing = dim_listings_latest_rows.listing
  GROUP BY
    fct_bookings_rows.metric_time__day
    , dim_listings_latest_rows.capacity_latest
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

, views_by_day_and_capacity_latest AS (
  SELECT
    fct_views_rows.metric_time__day AS metric_time__day
    , dim_listings_latest_rows.capacity_latest AS listing__capacity_latest
    , SUM(fct_views_rows.__views) AS views
  FROM fct_views_rows
  LEFT OUTER JOIN
    dim_listings_latest_rows
  ON
    fct_views_rows.listing = dim_listings_latest_rows.listing
  GROUP BY
    fct_views_rows.metric_time__day
    , dim_listings_latest_rows.capacity_latest
)

SELECT
  COALESCE(bookings_by_day_and_capacity_latest.metric_time__day, views_by_day_and_capacity_latest.metric_time__day) AS metric_time__day
  , COALESCE(bookings_by_day_and_capacity_latest.listing__capacity_latest, views_by_day_and_capacity_latest.listing__capacity_latest) AS listing__capacity_latest
  , MAX(bookings_by_day_and_capacity_latest.bookings) AS bookings
  , MAX(views_by_day_and_capacity_latest.views) AS views
FROM bookings_by_day_and_capacity_latest
FULL OUTER JOIN
  views_by_day_and_capacity_latest
ON
  (
    bookings_by_day_and_capacity_latest.listing__capacity_latest = views_by_day_and_capacity_latest.listing__capacity_latest
  ) AND (
    bookings_by_day_and_capacity_latest.metric_time__day = views_by_day_and_capacity_latest.metric_time__day
  )
GROUP BY
  COALESCE(bookings_by_day_and_capacity_latest.metric_time__day, views_by_day_and_capacity_latest.metric_time__day)
  , COALESCE(bookings_by_day_and_capacity_latest.listing__capacity_latest, views_by_day_and_capacity_latest.listing__capacity_latest)
ORDER BY metric_time__day DESC, listing__capacity_latest, bookings DESC, views
LIMIT 10
