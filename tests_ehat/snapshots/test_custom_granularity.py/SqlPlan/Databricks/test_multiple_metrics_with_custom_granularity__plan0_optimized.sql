test_name: test_multiple_metrics_with_custom_granularity
test_filename: test_custom_granularity.py
sql_engine: Databricks
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  SELECT
    1 AS __bookings
    , DATE_TRUNC('day', ds) AS ds__day
  FROM ***************************.fct_bookings
)

, bookings_by_alien_day AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , SUM(fct_bookings_rows.__bookings) AS bookings
  FROM fct_bookings_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    fct_bookings_rows.ds__day = mf_time_spine.ds
  GROUP BY
    mf_time_spine.alien_day
)

, dim_listings_latest_rows AS (
  -- Read Elements From Semantic Model 'listings_latest'
  SELECT
    1 AS __listings
    , DATE_TRUNC('day', created_at) AS ds__day
  FROM ***************************.dim_listings_latest
)

, listings_by_alien_day AS (
  -- Metric Time Dimension 'ds'
  -- Join to Custom Granularity Dataset
  SELECT
    mf_time_spine.alien_day AS metric_time__alien_day
    , SUM(dim_listings_latest_rows.__listings) AS listings
  FROM dim_listings_latest_rows
  LEFT OUTER JOIN
    ***************************.mf_time_spine
  ON
    dim_listings_latest_rows.ds__day = mf_time_spine.ds
  GROUP BY
    mf_time_spine.alien_day
)

SELECT
  COALESCE(bookings_by_alien_day.metric_time__alien_day, listings_by_alien_day.metric_time__alien_day) AS metric_time__alien_day
  , MAX(bookings_by_alien_day.bookings) AS bookings
  , MAX(listings_by_alien_day.listings) AS listings
FROM bookings_by_alien_day
FULL OUTER JOIN
  listings_by_alien_day
ON
  bookings_by_alien_day.metric_time__alien_day = listings_by_alien_day.metric_time__alien_day
GROUP BY
  COALESCE(bookings_by_alien_day.metric_time__alien_day, listings_by_alien_day.metric_time__alien_day)
