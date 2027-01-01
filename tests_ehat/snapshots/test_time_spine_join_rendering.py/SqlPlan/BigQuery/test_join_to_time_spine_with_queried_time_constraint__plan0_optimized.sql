test_name: test_join_to_time_spine_with_queried_time_constraint
test_filename: test_time_spine_join_rendering.py
docstring:
  Test case where metric that fills nulls is queried with metric time and a time constraint. Should apply constraint twice.
sql_engine: BigQuery
---
WITH filtered_mf_time_spine AS (
  -- Read From Time Spine 'mf_time_spine'
  SELECT
    ds AS metric_time__day
  FROM ***************************.mf_time_spine
  WHERE ds BETWEEN '2020-01-03' AND '2020-01-05'
)

, filtered_fct_bookings AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    TIMESTAMP_TRUNC(ds, day) AS metric_time__day
    , 1 AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
  WHERE TIMESTAMP_TRUNC(ds, day) BETWEEN '2020-01-03' AND '2020-01-05'
)

, bookings_fill_nulls_with_0_by_day AS (
  SELECT
    metric_time__day
    , SUM(__bookings_fill_nulls_with_0) AS __bookings_fill_nulls_with_0
  FROM filtered_fct_bookings
  GROUP BY
    metric_time__day
)

, filtered_bookings_fill_nulls_with_0_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    filtered_mf_time_spine.metric_time__day AS metric_time__day
    , bookings_fill_nulls_with_0_by_day.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM filtered_mf_time_spine
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day
  ON
    filtered_mf_time_spine.metric_time__day = bookings_fill_nulls_with_0_by_day.metric_time__day
  WHERE filtered_mf_time_spine.metric_time__day BETWEEN '2020-01-03' AND '2020-01-05'
)

SELECT
  metric_time__day
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM filtered_bookings_fill_nulls_with_0_by_day
