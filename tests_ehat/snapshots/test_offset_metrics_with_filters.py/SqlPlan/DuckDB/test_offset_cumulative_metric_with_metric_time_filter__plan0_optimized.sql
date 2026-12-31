test_name: test_offset_cumulative_metric_with_metric_time_filter
test_filename: test_offset_metrics_with_filters.py
docstring:
  Tests querying a cumulative metric that is offset with a filter on metric time.
sql_engine: DuckDB
expectation_description:
  The metric_time filter should be applied on the time spine / output side of the
  cumulative offset, ideally by pushing it to the time spine before the join
  rather than inside the pre-offset cumulative input.
---
WITH mf_time_spine_rows AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
)

, filtered_mf_time_spine AS (
  SELECT
    metric_time__day
  FROM mf_time_spine_rows
  WHERE metric_time__day = '2020-01-01'
)

, fct_bookings_rows AS (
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
    , SUM(__bookings) AS __bookings
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookings_by_day_2 AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , SUM(bookings_by_day.__bookings) AS __bookings
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookings_by_day
  ON
    (
      bookings_by_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      bookings_by_day.metric_time__day > mf_time_spine.ds - INTERVAL 7 day
    )
  GROUP BY
    mf_time_spine.ds
)

, trailing_7_days_bookings_1_week_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    filtered_mf_time_spine.metric_time__day AS metric_time__day
    , bookings_by_day_2.__bookings AS trailing_7_days_bookings_1_week_ago
  FROM filtered_mf_time_spine
  INNER JOIN
    bookings_by_day_2
  ON
    filtered_mf_time_spine.metric_time__day - INTERVAL 1 week = bookings_by_day_2.metric_time__day
)

SELECT
  metric_time__day
  , trailing_7_days_bookings_1_week_ago AS trailing_7_days_bookings_offset_1_week
FROM trailing_7_days_bookings_1_week_ago_by_day
