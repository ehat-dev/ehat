test_name: test_nested_fill_nulls_without_time_spine_multi_metric
test_filename: test_derived_metric_rendering.py
sql_engine: Databricks
---
WITH bookings_fill_nulls_with_0_without_time_spine_by_day AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS __bookings_fill_nulls_with_0_without_time_spine
  FROM ***************************.fct_bookings
  GROUP BY
    DATE_TRUNC('day', ds)
)

, bookings_fill_nulls_with_0_without_time_spine_by_day_2 AS (
  SELECT
    metric_time__day
    , COALESCE(__bookings_fill_nulls_with_0_without_time_spine, 0) AS bookings_fill_nulls_with_0_without_time_spine
  FROM bookings_fill_nulls_with_0_without_time_spine_by_day
)

, twice_bookings_fill_nulls_with_0_without_time_spine_by_day AS (
  SELECT
    metric_time__day
    , 2 * bookings_fill_nulls_with_0_without_time_spine AS twice_bookings_fill_nulls_with_0_without_time_spine
  FROM bookings_fill_nulls_with_0_without_time_spine_by_day_2
)

, nested_fill_nulls_without_time_spine_by_day AS (
  SELECT
    metric_time__day
    , 3 * twice_bookings_fill_nulls_with_0_without_time_spine AS nested_fill_nulls_without_time_spine
  FROM twice_bookings_fill_nulls_with_0_without_time_spine_by_day
)

, listings_by_day AS (
  -- Read Elements From Semantic Model 'listings_latest'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', created_at) AS metric_time__day
    , SUM(1) AS listings
  FROM ***************************.dim_listings_latest
  GROUP BY
    DATE_TRUNC('day', created_at)
)

SELECT
  COALESCE(nested_fill_nulls_without_time_spine_by_day.metric_time__day, listings_by_day.metric_time__day) AS metric_time__day
  , MAX(nested_fill_nulls_without_time_spine_by_day.nested_fill_nulls_without_time_spine) AS nested_fill_nulls_without_time_spine
  , MAX(listings_by_day.listings) AS listings
FROM nested_fill_nulls_without_time_spine_by_day
FULL OUTER JOIN
  listings_by_day
ON
  nested_fill_nulls_without_time_spine_by_day.metric_time__day = listings_by_day.metric_time__day
GROUP BY
  COALESCE(nested_fill_nulls_without_time_spine_by_day.metric_time__day, listings_by_day.metric_time__day)
