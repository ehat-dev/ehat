test_name: test_nested_offset_metric_with_non_queried_element_in_filter
test_filename: test_offset_metrics_with_filters.py
docstring:
  Tests that a non-queried filter element does not remain in the aggregation grain.
sql_engine: DuckDB
expectation_description:
  The non-queried listing filter should be available for filtering the nested
  offset metric, but it should not remain part of the aggregation grain after
  filtering.
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , listing_id AS listing
    , 1 AS bookings
  FROM ***************************.fct_bookings
)

, bookings_by_day AS (
  SELECT
    metric_time__day
    , SUM(bookings) AS __bookings
  FROM fct_bookings_rows
  WHERE listing = '1'
  GROUP BY
    metric_time__day
)

, bookings_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_by_day.__bookings AS bookings
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_by_day
  ON
    mf_time_spine_rows.metric_time__day - INTERVAL 5 day = bookings_by_day.metric_time__day
)

, bookings_offset_once_by_day AS (
  SELECT
    metric_time__day
    , 2 * bookings AS bookings_offset_once
  FROM bookings_by_day_2
)

, bookings_offset_once_by_day_2 AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine_rows.metric_time__day AS metric_time__day
    , bookings_offset_once_by_day.bookings_offset_once AS bookings_offset_once
  FROM mf_time_spine_rows
  INNER JOIN
    bookings_offset_once_by_day
  ON
    mf_time_spine_rows.metric_time__day - INTERVAL 2 day = bookings_offset_once_by_day.metric_time__day
)

SELECT
  metric_time__day
  , 2 * bookings_offset_once AS bookings_offset_twice
FROM bookings_offset_once_by_day_2
