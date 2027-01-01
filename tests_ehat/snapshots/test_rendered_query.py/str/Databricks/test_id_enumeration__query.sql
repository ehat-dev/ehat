test_name: test_id_enumeration
test_filename: test_rendered_query.py
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , 1 AS __bookings
  FROM ***************************.fct_bookings
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings) AS bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , 1 AS __listings
  FROM ***************************.dim_listings_latest
)

, listings_by_day AS (
  SELECT
    metric_time__day
    , SUM(__listings) AS listings
  FROM dim_listings_latest_rows
  GROUP BY
    metric_time__day
)

SELECT
  COALESCE(bookings_by_day.metric_time__day, listings_by_day.metric_time__day) AS metric_time__day
  , MAX(bookings_by_day.bookings) AS bookings
  , MAX(listings_by_day.listings) AS listings
FROM bookings_by_day
FULL OUTER JOIN
  listings_by_day
ON
  bookings_by_day.metric_time__day = listings_by_day.metric_time__day
GROUP BY
  COALESCE(bookings_by_day.metric_time__day, listings_by_day.metric_time__day)
