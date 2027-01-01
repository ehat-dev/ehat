test_name: test_derived_offset_cumulative_metric
test_filename: test_derived_metric_rendering.py
sql_engine: Postgres
---
WITH fct_bookings_rows AS (
  -- Read Elements From Semantic Model 'bookings_source'
  -- Metric Time Dimension 'ds'
  SELECT
    DATE_TRUNC('day', ds) AS metric_time__day
    , guest_id AS __bookers
  FROM ***************************.fct_bookings
)

, distinct_day AS (
  SELECT
    metric_time__day
  FROM fct_bookings_rows
  GROUP BY
    metric_time__day
)

, bookers_by_day AS (
  -- Join Self Over Time Range
  SELECT
    mf_time_spine.ds AS metric_time__day
    , COUNT(DISTINCT fct_bookings_rows.__bookers) AS __bookers
  FROM ***************************.mf_time_spine
  INNER JOIN
    distinct_day
  ON
    (
      distinct_day.metric_time__day <= mf_time_spine.ds
    ) AND (
      distinct_day.metric_time__day > mf_time_spine.ds - MAKE_INTERVAL(days => 2)
    )
  INNER JOIN
    fct_bookings_rows
  ON
    distinct_day.metric_time__day = fct_bookings_rows.metric_time__day
  GROUP BY
    mf_time_spine.ds
)

, every_2_days_bookers_2_days_ago_by_day AS (
  -- Join to Time Spine Dataset
  SELECT
    mf_time_spine.ds AS metric_time__day
    , bookers_by_day.__bookers AS every_2_days_bookers_2_days_ago
  FROM ***************************.mf_time_spine
  INNER JOIN
    bookers_by_day
  ON
    mf_time_spine.ds - MAKE_INTERVAL(days => 2) = bookers_by_day.metric_time__day
)

SELECT
  metric_time__day
  , every_2_days_bookers_2_days_ago AS every_2_days_bookers_2_days_ago
FROM every_2_days_bookers_2_days_ago_by_day
