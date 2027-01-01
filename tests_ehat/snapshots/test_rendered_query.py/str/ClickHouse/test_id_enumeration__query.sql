test_name: test_id_enumeration
test_filename: test_rendered_query.py
sql_engine: ClickHouse
---
WITH bookings_by_day AS (
  SELECT
    toStartOfDay(ds) AS metric_time__day
    , SUM(1) AS bookings
  FROM ***************************.fct_bookings
  GROUP BY
    toStartOfDay(ds)
)

, listings_by_day AS (
  SELECT
    toStartOfDay(created_at) AS metric_time__day
    , SUM(1) AS listings
  FROM ***************************.dim_listings_latest
  GROUP BY
    toStartOfDay(created_at)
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
SETTINGS join_use_nulls = 1
