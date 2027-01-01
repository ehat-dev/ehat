test_name: test_join_to_time_spine_with_queried_time_constraint
test_filename: test_time_spine_join_rendering.py
docstring:
  Test case where metric that fills nulls is queried with metric time and a time constraint. Should apply constraint twice.
sql_engine: Databricks
---
WITH bookings_fill_nulls_with_0_by_day AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , SUM(1) AS __bookings_fill_nulls_with_0
  FROM ***************************.fct_bookings
  WHERE DATE_TRUNC('day', ds) BETWEEN '2020-01-03' AND '2020-01-05'
  GROUP BY
    DATE_TRUNC('day', ds)
)

, filtered_bookings_fill_nulls_with_0_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookings_fill_nulls_with_0_by_day.__bookings_fill_nulls_with_0 AS __bookings_fill_nulls_with_0
  FROM ***************************.mf_time_spine
  LEFT OUTER JOIN
    bookings_fill_nulls_with_0_by_day
  ON
    mf_time_spine.ds = bookings_fill_nulls_with_0_by_day.metric_time__day
  WHERE (
    mf_time_spine.ds BETWEEN '2020-01-03' AND '2020-01-05'
  ) AND (
    mf_time_spine.ds BETWEEN '2020-01-03' AND '2020-01-05'
  )
)

SELECT
  metric_time__day
  , COALESCE(__bookings_fill_nulls_with_0, 0) AS bookings_fill_nulls_with_0
FROM filtered_bookings_fill_nulls_with_0_by_day
